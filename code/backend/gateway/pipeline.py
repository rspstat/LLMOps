import hashlib
import logging
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace

from gateway.live_stream import LiveStream, open_stream
from gateway.trace import TraceRecorder
from guards.base import GuardAction, GuardResult
from guards.detectors import InjectionDetector
from guards.input_guard import InputGuard
from guards.output_guard import OutputGuard, StreamingOutputGuard
from guards.output_safety import OutputSafety, SafetyVerdict
from guards.pii import Masker, count_kinds, find_pii
from providers.base import (
    ChatMessage,
    Provider,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    estimate_tokens,
)
from providers.breaker import BreakerConfig, Breakers
from providers.registry import Candidate, ProviderRegistry
from rag.context import with_context
from rag.index import Hit, Retriever
from router.base import JudgeRecord, RouteDecision, Router

logger = logging.getLogger("llmops.pipeline")


class ProviderUnavailableError(Exception):
    """The routed provider and every fallback failed."""


@dataclass(frozen=True, slots=True)
class Price:
    """USD per 1M tokens."""

    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        total = prompt_tokens * self.input_per_mtok + completion_tokens * self.output_per_mtok
        return total / 1_000_000


@dataclass(frozen=True, slots=True)
class Blocked:
    guard: GuardResult


@dataclass(frozen=True, slots=True)
class Completed:
    """`route` is what the router chose; `fallback_used` says a different provider answered.

    `baseline_cost_usd` is what the same tokens would have cost at the frontier price: the
    "everything goes to the strongest model" reference that savings are measured against. It is
    None when no frontier price is configured. It is an estimate: the frontier model would count
    its own tokens, which can differ a little from the model that actually answered.
    """

    response: ProviderResponse
    route: RouteDecision
    provider: str
    fallback_used: bool
    baseline_cost_usd: float | None = None
    pii_masked: int = 0  # values replaced in the request before it left the gateway
    output_action: GuardAction | None = None  # None when the output guard is switched off


@dataclass(frozen=True, slots=True)
class _Prepared:
    """A request that passed the input guard: what the provider loop needs."""

    request: ProviderRequest
    route: RouteDecision
    masker: Masker | None
    prompt: str  # what the user wrote, as the models and the judges see it (masked)


def _elapsed_ms(start: float) -> int:
    return int((time.perf_counter() - start) * 1000)


class Pipeline:
    """Input guard -> router -> provider (with failover) -> output guard, one trace event each.

    When the router consulted a judge, a `judge` event is recorded just before the `router`
    event. The router event's latency covers the whole routing step, judge call included.
    Every provider attempt gets its own `provider` event, so a failover shows both attempts.
    A model that keeps failing is passed over (`provider` / `skipped`) and asked only if the
    others fail too.

    Personal data masked at the input never leaves the gateway: the judge and the models see
    placeholders, and the originals are put back into the answer after the output guard. The
    trace never holds detected personal data, whatever the guard settings are.
    """

    def __init__(
        self,
        *,
        guard: InputGuard,
        router: Router,
        providers: ProviderRegistry,
        prices: dict[str, Price],
        max_output_tokens: int,
        store_content: bool = False,
        judge_price: Price | None = None,
        safety_price: Price | None = None,
        retriever: Retriever | None = None,
        retrieval_top_k: int = 3,
        retrieval_min_score: float = 0.0,
        output_guard: OutputGuard | None = None,
        output_safety: OutputSafety | None = None,
        injection_detector: InjectionDetector | None = None,
        breakers: Breakers | None = None,
    ) -> None:
        self._breakers = breakers or Breakers(BreakerConfig(failures=0))
        self._guard = guard
        self._detector = injection_detector
        self._output_guard = output_guard if output_guard and output_guard.enabled else None
        self._output_safety = output_safety
        self._router = router
        self._providers = providers
        self._prices = prices
        self._judge_price = judge_price or Price()
        self._safety_price = safety_price or Price()
        self._retriever = retriever
        self._retrieval_top_k = retrieval_top_k
        self._retrieval_min_score = retrieval_min_score
        self._max_output_tokens = max_output_tokens
        self._store_content = store_content

    async def run(
        self,
        recorder: TraceRecorder,
        messages: Sequence[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        client_request_id: str | None = None,
        client: str | None = None,
    ) -> Blocked | Completed:
        prepared = await self._prepare(
            recorder,
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            client_request_id=client_request_id,
            client=client,
        )
        if isinstance(prepared, Blocked):
            return prepared
        request, route, masker = prepared.request, prepared.route, prepared.masker
        for candidate, fallback in self._candidates(recorder, route):
            price = self._prices.get(candidate.route or "", Price())
            response = await self._attempt(
                recorder, candidate.provider, request, route, price, fallback=fallback
            )
            if response is not None:
                baseline = self._baseline_cost(response)
                response, output_action = await self._screen_output(
                    recorder, response, masker, prepared.prompt
                )
                return Completed(
                    response,
                    route,
                    candidate.provider.name,
                    fallback_used=fallback,
                    baseline_cost_usd=baseline,
                    pii_masked=sum(masker.counts.values()) if masker else 0,
                    output_action=output_action,
                )
        raise ProviderUnavailableError("the routed provider and every fallback failed")

    async def run_stream(
        self,
        recorder: TraceRecorder,
        messages: Sequence[ChatMessage],
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
        client_request_id: str | None = None,
        client: str | None = None,
    ) -> Blocked | LiveStream:
        """Like `run`, but the answer is handed over while the model writes it.

        A provider is replaced by the next one only while nothing has arrived from it; once the
        first item is in, that provider's answer is the answer and a later failure ends it where
        it is. The provider and output-guard events are recorded when the stream ends.
        """
        prepared = await self._prepare(
            recorder,
            messages,
            max_tokens=max_tokens,
            temperature=temperature,
            client_request_id=client_request_id,
            client=client,
        )
        if isinstance(prepared, Blocked):
            return prepared
        request, route, masker = prepared.request, prepared.route, prepared.masker
        prompt_estimate = sum(estimate_tokens(m.content) for m in request.messages)
        for candidate, fallback in self._candidates(recorder, route):
            breaker = self._breakers.of(candidate.provider)
            start = time.perf_counter()
            items = open_stream(candidate.provider, request)
            breaker.begin()
            try:
                first = await anext(items)
            except (ProviderError, StopAsyncIteration) as exc:
                breaker.failed(exc)
                recorder.record(
                    "provider",
                    "error",
                    latency_ms=_elapsed_ms(start),
                    detail={
                        "provider": candidate.provider.name,
                        "route": route.route.value,
                        "fallback": fallback,
                        "error": str(exc) or "the stream ended before its first item",
                    },
                )
                continue
            except BaseException:
                breaker.abandoned()
                raise
            return LiveStream(
                recorder=recorder,
                provider=candidate.provider.name,
                route=route,
                fallback_used=fallback,
                price=self._prices.get(candidate.route or "", Price()),
                baseline_price=self._prices.get("frontier", Price()),
                masker=masker,
                screen=StreamingOutputGuard(
                    self._output_guard, hold=0 if self._output_guard is None else None
                ),
                first=first,
                items=items,
                started=start,
                first_item_ms=_elapsed_ms(start),
                prompt_estimate=prompt_estimate,
                breaker=breaker,
            )
        raise ProviderUnavailableError("the routed provider and every fallback failed")

    def _candidates(
        self, recorder: TraceRecorder, route: RouteDecision
    ) -> Iterator[tuple[Candidate, bool]]:
        """The failover chain with the models that keep failing moved to the end, each with
        whether it is a fallback (not the model the router chose).

        Nothing is dropped: if every other model fails, a passed-over one is still asked, so
        no request fails that would have been answered without the breaker.
        """
        chain = self._providers.failover_chain(route.route.value)
        passed_over: list[Candidate] = []
        reported = 0
        for candidate in chain:
            if self._breakers.of(candidate.provider).is_open():
                passed_over.append(candidate)
                continue
            for skipped in passed_over[reported:]:
                recorder.record(
                    "provider",
                    "skipped",
                    detail={
                        "provider": skipped.provider.name,
                        "route": route.route.value,
                        "reason": "circuit_open",
                    },
                )
            reported = len(passed_over)
            yield candidate, candidate is not chain[0]
        for candidate in passed_over:
            yield candidate, candidate is not chain[0]

    async def _prepare(
        self,
        recorder: TraceRecorder,
        messages: Sequence[ChatMessage],
        *,
        max_tokens: int | None,
        temperature: float | None,
        client_request_id: str | None,
        client: str | None,
    ) -> Blocked | _Prepared:
        """Input guard and routing: everything before a model is called."""
        all_text = "\n".join(m.content for m in messages)

        start = time.perf_counter()
        config = self._guard.config
        suspect = "\n".join(m.content for m in messages if m.role in config.injection_roles)
        guard = self._guard.check(all_text, injection_text=suspect)
        classifier: dict = {}
        if not guard.blocked and self._detector is not None and suspect.strip():
            guard, classifier = await self._classify(guard, suspect)
        masker = None
        if not guard.blocked and config.pii_action == "mask":
            masker = Masker([m.content for m in messages], config.pii_kinds)
            messages = [replace(m, content=masker.mask(m.content)) for m in messages]
            if masker.counts:
                guard = GuardResult(GuardAction.MASK, "pii_masked", guard.score)

        # What gets hashed and (optionally) stored is always the redacted text.
        redacted = Masker([all_text]).mask(all_text)
        detail: dict = {
            "reason": guard.reason,
            "input_chars": len(all_text),
            "input_sha256": hashlib.sha256(redacted.encode()).hexdigest()[:16],
            **classifier,
        }
        found = count_kinds(find_pii(all_text, config.pii_kinds))
        if config.pii_action != "off" and found:
            detail["pii"] = found
        if client_request_id:
            detail["client_request_id"] = client_request_id
        if client:
            detail["api_key"] = client  # the key's name, never the key
        if self._store_content:
            detail["input"] = redacted
        recorder.record(
            "guard",
            guard.action.value,
            confidence=guard.score,
            latency_ms=_elapsed_ms(start),
            detail=detail,
        )
        if guard.blocked:
            return Blocked(guard)

        user_text = "\n".join(m.content for m in messages if m.role == "user")
        start = time.perf_counter()
        route = await self._router.route(user_text)
        if route.judge is not None:
            self._record_judge(recorder, route.judge)
        recorder.record(
            "router",
            route.route.value,
            confidence=route.confidence,
            latency_ms=_elapsed_ms(start),
            detail={"reason": route.reason, **route.detail},
        )

        # Reference passages go to the model only; the router judged the question as asked.
        question = next((m.content for m in reversed(messages) if m.role == "user"), "")
        hits = await self._retrieve(recorder, question)
        if hits:
            messages = with_context(messages, hits)
        request = ProviderRequest(
            messages=tuple(messages),
            max_tokens=min(max_tokens or self._max_output_tokens, self._max_output_tokens),
            temperature=temperature,
        )
        return _Prepared(request, route, masker, user_text)

    async def _retrieve(self, recorder: TraceRecorder, question: str) -> list[Hit]:
        """The document passages worth giving the model with this question, best first.

        Searching runs locally. If it fails the request goes on without passages and the trace
        says so, as with the router's judge. The trace keeps where the passages came from and
        how well they matched, not their text.
        """
        if self._retriever is None or not question.strip():
            return []
        start = time.perf_counter()
        try:
            found = await self._retriever.search(question, self._retrieval_top_k)
        except Exception as exc:  # a broken search must not take request serving down
            logger.warning("retrieval failed: %s", type(exc).__name__)
            recorder.record(
                "retrieval",
                "error",
                latency_ms=_elapsed_ms(start),
                detail={"retriever": self._retriever.name, "error": type(exc).__name__},
            )
            return []
        hits = [h for h in found if h.score >= self._retrieval_min_score]
        best = max((h.score for h in found), default=None)
        recorder.record(
            "retrieval",
            "hit" if hits else "miss",
            confidence=best,
            latency_ms=_elapsed_ms(start),
            detail={
                "retriever": self._retriever.name,
                "k": self._retrieval_top_k,
                "min_score": self._retrieval_min_score,
                "passages": [{"id": h.chunk.id, "score": round(h.score, 4)} for h in hits],
            },
        )
        return hits

    async def _classify(self, guard: GuardResult, text: str) -> tuple[GuardResult, dict]:
        """The classifier's second look at a request the rules let through.

        It runs locally, so it sees the text as sent. If it fails, the rules' verdict stands
        (the same choice the router makes when its judge fails) and the trace says so.
        """
        try:
            score = await self._detector.score(text)
        except Exception as exc:  # a broken model must not take request serving down
            logger.warning("injection classifier failed: %s", type(exc).__name__)
            return guard, {"classifier_error": type(exc).__name__}
        detail = {
            "classifier": self._detector.name,
            "classifier_score": round(score, 4),
            "classifier_threshold": self._detector.threshold,
        }
        if score >= self._detector.threshold:
            return GuardResult(GuardAction.BLOCK, "prompt_injection:classifier", score), detail
        return GuardResult(guard.action, guard.reason, score), detail

    async def _screen_output(
        self,
        recorder: TraceRecorder,
        response: ProviderResponse,
        masker: Masker | None,
        prompt: str,
    ) -> tuple[ProviderResponse, GuardAction | None]:
        """Run the output guard and the harm judge, then give the client its own values back.

        The harm judge reads the answer after the guard has redacted it, so personal data the
        model produced never goes to a judge either.
        """
        content, finish_reason, action = response.content, response.finish_reason, None
        if self._output_guard is not None:
            start = time.perf_counter()
            check = self._output_guard.check(content)
            detail: dict = {"reason": check.reason}
            if check.pii:
                detail["pii"] = check.pii
            recorder.record(
                "output_guard", check.action.value, latency_ms=_elapsed_ms(start), detail=detail
            )
            content, action = check.content, check.action
            if action is GuardAction.BLOCK:
                finish_reason = "content_filter"
        if self._output_safety is not None and action is not GuardAction.BLOCK:
            verdict = await self._output_safety.check(prompt, content)
            self._record_safety(recorder, verdict)
            if verdict.harmful:
                content, action, finish_reason = "", GuardAction.BLOCK, "content_filter"
            elif action is None:
                action = GuardAction.ALLOW
        if masker is not None:
            content = masker.restore(content)
        return replace(response, content=content, finish_reason=finish_reason), action

    def _record_safety(self, recorder: TraceRecorder, verdict: SafetyVerdict) -> None:
        detail: dict = {
            "reason": verdict.reason,
            "policy_version": self._output_safety.config.policy_version,
            "threshold": self._output_safety.config.threshold,
        }
        if verdict.windows > 1:
            detail["windows"] = verdict.windows
        if verdict.unread_chars:
            detail["unread_chars"] = verdict.unread_chars
        if verdict.error:
            detail["error"] = verdict.error
        if verdict.probabilities:
            detail["probabilities"] = verdict.probabilities
        recorder.record(
            "output_safety",
            "error" if verdict.error else "harmful" if verdict.harmful else "safe",
            confidence=verdict.p_harmful,
            model=verdict.model,
            prompt_tokens=verdict.input_tokens or None,
            completion_tokens=verdict.output_tokens or None,
            cost_usd=self._safety_price.cost(verdict.input_tokens, verdict.output_tokens),
            latency_ms=verdict.latency_ms,
            detail=detail,
        )

    def _baseline_cost(self, response: ProviderResponse) -> float | None:
        price = self._prices.get("frontier", Price())
        if price == Price():
            return None  # no frontier price configured, so there is nothing to compare against
        return price.cost(response.prompt_tokens, response.completion_tokens)

    def _record_judge(self, recorder: TraceRecorder, judge: JudgeRecord) -> None:
        detail: dict = {"provider": judge.provider, "policy_version": judge.policy_version}
        if not judge.ok:
            recorder.record(
                "judge",
                "error",
                latency_ms=judge.latency_ms,
                detail={**detail, "error": judge.error},
            )
            return
        recorder.record(
            "judge",
            str(judge.choice),
            confidence=judge.confidence,
            model=judge.model,
            prompt_tokens=judge.input_tokens,
            completion_tokens=judge.output_tokens,
            cost_usd=self._judge_price.cost(judge.input_tokens, judge.output_tokens),
            latency_ms=judge.latency_ms,
            detail={**detail, "probabilities": dict(judge.probabilities or {})},
        )

    async def _attempt(
        self,
        recorder: TraceRecorder,
        provider: Provider,
        request: ProviderRequest,
        route: RouteDecision,
        price: Price,
        *,
        fallback: bool,
    ) -> ProviderResponse | None:
        start = time.perf_counter()
        detail: dict = {"provider": provider.name, "route": route.route.value, "fallback": fallback}
        breaker = self._breakers.of(provider)
        breaker.begin()
        try:
            response = await provider.complete(request)
        except ProviderError as exc:
            breaker.failed(exc)
            recorder.record(
                "provider",
                "error",
                latency_ms=_elapsed_ms(start),
                detail={**detail, "error": str(exc)},
            )
            return None
        except BaseException:
            breaker.abandoned()
            raise
        breaker.succeeded()

        detail["finish_reason"] = response.finish_reason
        # Kept with the request so that savings stay those of the prices in force at the time.
        baseline = self._baseline_cost(response)
        if baseline is not None:
            detail["baseline_cost_usd"] = baseline
        recorder.record(
            "provider",
            "ok",
            model=response.model,
            prompt_tokens=response.prompt_tokens,
            completion_tokens=response.completion_tokens,
            cost_usd=price.cost(response.prompt_tokens, response.completion_tokens),
            latency_ms=_elapsed_ms(start),
            detail=detail,
        )
        return response
