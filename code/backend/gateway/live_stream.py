"""An answer passed on while the model is still writing it (STREAM_MODE=live).

What differs from the buffered path, and why:

- The output guard cannot see the whole answer first. `StreamingOutputGuard` holds the last
  characters back, so a value split over two pieces is still caught; a blocking verdict stops the
  answer where it is and what was sent before stays sent. A canary never leaves the gateway.
- A provider can be replaced only before its first item arrived. Later failures end the answer.
- Cost and the output-guard verdict are known only at the end, after the response headers went
  out. They are recorded in the trace (and so in the dashboard and budget), not in headers.
- The trace events of the provider and the output guard are written when the stream ends, or is
  abandoned by the client, with token counts estimated if the server never reported them.
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import suppress
from typing import TYPE_CHECKING

from gateway.trace import TraceRecorder
from guards.output_guard import StreamingOutputGuard
from guards.pii import Masker
from providers.base import (
    CHARS_PER_TOKEN,
    Provider,
    ProviderError,
    ProviderRequest,
    StreamDelta,
    StreamDone,
    StreamingProvider,
)
from providers.breaker import CircuitBreaker
from router.base import RouteDecision

if TYPE_CHECKING:
    from gateway.pipeline import Price

StreamItem = StreamDelta | StreamDone


async def _whole_answer(provider: Provider, request: ProviderRequest) -> AsyncIterator[StreamItem]:
    """A provider that cannot stream: its finished answer, as one delta and the end marker."""
    response = await provider.complete(request)
    yield StreamDelta(response.content, response.model)
    yield StreamDone(
        response.model, response.prompt_tokens, response.completion_tokens, response.finish_reason
    )


def open_stream(provider: Provider, request: ProviderRequest) -> AsyncIterator[StreamItem]:
    if isinstance(provider, StreamingProvider):
        return provider.stream(request)
    return _whole_answer(provider, request)


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


class LiveStream:
    """One streamed answer. Read it with `pieces()`, then call `aclose()` (safe to call twice).

    Known before the first byte: `route`, `provider`, `fallback_used`, `pii_masked`, `model`.
    Known once `pieces()` has ended: `finish_reason`, `usage`, `error`.
    """

    def __init__(
        self,
        *,
        recorder: TraceRecorder,
        provider: str,
        route: RouteDecision,
        fallback_used: bool,
        price: Price,
        baseline_price: Price,
        masker: Masker | None,
        screen: StreamingOutputGuard,
        first: StreamItem,
        items: AsyncIterator[StreamItem],
        started: float,
        first_item_ms: int,
        prompt_estimate: int,
        breaker: CircuitBreaker | None = None,
    ) -> None:
        self._breaker = breaker
        self.provider = provider
        self.route = route
        self.fallback_used = fallback_used
        self.pii_masked = sum(masker.counts.values()) if masker else 0
        self.model = first.model or provider
        self.finish_reason = "stop"
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self.error: str | None = None  # set when the model's stream failed after it had begun

        self._recorder = recorder
        self._price = price
        self._baseline_price = baseline_price
        self._masker = masker
        self._screen = screen
        self._first = first
        self._items = items
        self._started = started
        self._first_item_ms = first_item_ms
        self._prompt_estimate = prompt_estimate
        self._chars = 0  # characters received from the model, released or not
        self._done: StreamDone | None = None
        self._guard_ms = 0
        self._finalized = False

    async def pieces(self) -> AsyncIterator[str]:
        """The answer's text as it may be sent: screened, with the client's own values restored."""
        try:
            try:
                async for item in self._all_items():
                    if isinstance(item, StreamDone):
                        self._done = item
                        continue
                    self._chars += len(item.text)
                    released = self._screened(self._screen.feed, item.text)
                    if released:
                        yield self._restore(released)
                    if self._screen.blocked:
                        await self._close_source()
                        break
            except ProviderError as exc:
                self.error = str(exc)
            if self._done is None and not self._screen.blocked and self.error is None:
                self.error = "the stream ended without its final item"
            tail = self._screened(self._screen.finish)
            self._finalize()  # before the last yield, so a client leaving there loses nothing
            if tail:
                yield self._restore(tail)
        finally:
            self._finalize()

    async def aclose(self) -> None:
        """Stop reading the model's stream and make sure the trace says how the answer ended."""
        await self._close_source()
        self._finalize()

    async def _all_items(self) -> AsyncIterator[StreamItem]:
        yield self._first
        if isinstance(self._first, StreamDone):
            return
        async for item in self._items:
            yield item

    async def _close_source(self) -> None:
        close = getattr(self._items, "aclose", None)
        if close is not None:
            with suppress(Exception):
                await close()

    def _screened(self, step: Callable[..., str], *args: str) -> str:
        start = time.perf_counter()
        try:
            return step(*args)
        finally:
            self._guard_ms += _elapsed_ms(start)

    def _restore(self, text: str) -> str:
        return self._masker.restore(text) if self._masker is not None else text

    def _finalize(self) -> None:
        """Record the provider and output-guard events, once. Synchronous: nothing here awaits,
        so it still runs when the surrounding task is being cancelled."""
        if self._finalized:
            return
        self._finalized = True
        blocked = self._screen.blocked
        done = self._done
        aborted = done is None and not blocked and self.error is None
        estimated = done is None
        if done is not None:
            prompt_tokens, completion_tokens = done.prompt_tokens, done.completion_tokens
            self.model = done.model or self.model
            self.finish_reason = done.finish_reason
        else:
            prompt_tokens = self._prompt_estimate
            completion_tokens = self._chars // CHARS_PER_TOKEN if self._chars else 0
            self.finish_reason = "error" if self.error else "stop"
        if blocked:
            self.finish_reason = "content_filter"
        if self._breaker is not None:  # only now is it known how the model's stream went
            if self.error:
                self._breaker.failed()
            elif aborted:
                self._breaker.abandoned()
            else:
                self._breaker.succeeded()
        self.usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }

        detail: dict = {
            "provider": self.provider,
            "route": self.route.route.value,
            "fallback": self.fallback_used,
            "finish_reason": self.finish_reason,
            "streamed": True,
            "first_token_ms": self._first_item_ms,
        }
        if estimated:
            detail["estimated_usage"] = True  # the server never said how many tokens it used
        if aborted:
            detail["aborted"] = True  # the client left before the answer was complete
        if self._baseline_price.input_per_mtok or self._baseline_price.output_per_mtok:
            detail["baseline_cost_usd"] = self._baseline_price.cost(
                prompt_tokens, completion_tokens
            )
        if self.error:
            detail["error"] = self.error
            detail["mid_stream"] = True
        self._recorder.record(
            "provider",
            "error" if self.error else "ok",
            model=self.model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=self._price.cost(prompt_tokens, completion_tokens),
            latency_ms=_elapsed_ms(self._started),
            detail=detail,
        )

        action = self._screen.action
        if action is not None:
            guard_detail: dict = {"reason": blocked or ("pii" if self._screen.pii else "ok")}
            if self._screen.pii:
                guard_detail["pii"] = dict(sorted(self._screen.pii.items()))
            self._recorder.record(
                "output_guard", action.value, latency_ms=self._guard_ms, detail=guard_detail
            )
