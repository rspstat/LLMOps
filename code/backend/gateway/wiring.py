from gateway.pipeline import Pipeline, Price
from gateway.settings import Settings
from guards.detectors import ClassifierDetector
from guards.input_guard import InputGuard, InputGuardConfig
from guards.output_guard import OutputGuard, OutputGuardConfig
from guards.output_safety import OutputSafety, OutputSafetyConfig
from providers.breaker import BreakerConfig, Breakers, CircuitBreaker, GuardedJudge
from providers.classifier_decision import ClassifierDecisionProvider
from providers.decision import DecisionProvider
from providers.jev import JevProvider
from providers.llm_judge import LLMJudgeProvider
from providers.mock import MockProvider
from providers.mock_decision import MockDecisionProvider
from providers.openai_compat import OpenAICompatProvider
from providers.registry import ProviderRegistry
from rag.index import Retriever
from router.base import Router
from router.hybrid_router import HybridConfig, HybridRouter
from router.policy import get_policy
from router.rule_router import RouterConfig, RuleRouter


def build_registry(settings: Settings) -> ProviderRegistry:
    if settings.small_provider == "slm":
        small = OpenAICompatProvider(
            "slm",
            base_url=settings.slm_base_url,
            model=settings.slm_model,
            api_key=settings.slm_api_key.get_secret_value() or None,
            timeout_s=settings.provider_timeout_s,
            extra_body=settings.slm_extra_body,
        )
    else:
        small = MockProvider("mock-small")

    if settings.frontier_provider == "openai":
        frontier = OpenAICompatProvider(
            "openai",
            base_url=settings.frontier_base_url,
            model=settings.frontier_model,
            api_key=settings.openai_api_key.get_secret_value(),
            timeout_s=settings.provider_timeout_s,
            extra_body=settings.frontier_extra_body,
        )
    else:
        frontier = MockProvider("mock-frontier")

    # No stand-in provider: if one route's model is down the other route's model answers, and
    # if both are down the request fails with 502. (All-mock dev mode never fails over to
    # anything but its own mocks.)
    return ProviderRegistry(routes={"small": small, "frontier": frontier})


def build_injection_detector(settings: Settings) -> ClassifierDetector | None:
    """The optional classifier behind the injection rules. Loading fails at startup, not later."""
    if not (settings.guard_block_injection and settings.guard_classifier_dir):
        return None
    detector = ClassifierDetector(settings.guard_classifier_dir)
    if settings.guard_classifier_threshold is not None:
        detector.threshold = settings.guard_classifier_threshold
    return detector


def judge_price(settings: Settings) -> Price:
    """What one judge call is billed at."""
    if settings.judge_provider == "classifier":
        return Price()
    if settings.judge_provider == "llm":
        return model_price(settings, settings.llm_judge_route)
    return Price(settings.jev_price_in_per_mtok, settings.jev_price_out_per_mtok)


def model_price(settings: Settings, route: str) -> Price:
    if route == "small":
        return Price(settings.small_price_in_per_mtok, settings.small_price_out_per_mtok)
    return Price(settings.frontier_price_in_per_mtok, settings.frontier_price_out_per_mtok)


def build_judge(settings: Settings) -> DecisionProvider:
    if settings.judge_provider == "llm":
        return LLMJudgeProvider(build_registry(settings).routes[settings.llm_judge_route])
    if settings.judge_provider == "classifier":
        return ClassifierDecisionProvider(settings.router_classifier_dir)
    if settings.judge_provider == "jev":
        return JevProvider(
            "jev",
            url=settings.jev_base_url,
            model=settings.jev_model,
            api_key=settings.jev_api_key.get_secret_value(),
            timeout_s=settings.jev_timeout_s,
        )
    return MockDecisionProvider("mock-judge")


def build_output_safety(
    settings: Settings, judge: DecisionProvider | None = None
) -> OutputSafety | None:
    """The harmful-content check of answers, or None when it is switched off."""
    mode = settings.guard_output_harm_mode
    if mode == "off":
        return None
    if mode != "rules" and judge is None:
        judge = JevProvider(
            "jev-output-safety",
            url=settings.jev_base_url,
            model=settings.jev_model,
            api_key=settings.jev_api_key.get_secret_value(),
            timeout_s=settings.jev_timeout_s,
        )
    return OutputSafety(
        OutputSafetyConfig(
            mode=mode,
            threshold=settings.guard_output_harm_threshold,
            on_error=settings.guard_output_harm_on_error,
        ),
        judge,
    )


def build_retriever(settings: Settings) -> Retriever | None:
    """The document search, or None when RAG_INDEX_PATH is empty. Loading fails at startup."""
    if not settings.rag_index_path:
        return None
    from rag.embedding import E5Embedder  # needs the train group; imported only when used
    from rag.index import Index, IndexRetriever

    index = Index(settings.rag_index_path)
    return IndexRetriever(index, E5Embedder(index.model))


def breaker_config(settings: Settings) -> BreakerConfig:
    return BreakerConfig(settings.breaker_failures, settings.breaker_cooldown_s)


def build_router(settings: Settings, judge: DecisionProvider | None = None) -> Router:
    rules = RuleRouter(
        RouterConfig(
            long_prompt_chars=settings.router_long_prompt_chars,
            frontier_keywords=settings.router_frontier_keywords,
            default_confidence=settings.router_default_confidence,
        )
    )
    if settings.router_mode == "rules":
        return rules  # the judge is not even constructed, so no call can be made
    judge = judge or build_judge(settings)
    # A judge reached over the network can hang, and every request would wait for it. The harm
    # judge of answers is deliberately not guarded this way: skipping it would skip a check.
    if settings.judge_provider in ("jev", "llm") and settings.breaker_failures:
        judge = GuardedJudge(judge, CircuitBreaker(judge.name, breaker_config(settings)))
    return HybridRouter(
        rules,
        judge,
        HybridConfig(
            promote_threshold=settings.router_promote_threshold,
            judge_only=settings.router_mode == "judge_only",
            policy=get_policy(settings.router_policy),
        ),
    )


def build_pipeline(
    settings: Settings,
    registry: ProviderRegistry,
    judge: DecisionProvider | None = None,
    safety_judge: DecisionProvider | None = None,
    retriever: Retriever | None = None,
    breakers: Breakers | None = None,
) -> Pipeline:
    return Pipeline(
        breakers=breakers or Breakers(breaker_config(settings)),
        guard=InputGuard(
            InputGuardConfig(
                max_input_chars=settings.guard_max_input_chars,
                block_injection=settings.guard_block_injection,
                rules_version=settings.guard_injection_rules,
                injection_roles=settings.guard_injection_roles,
                pii_action=settings.guard_pii_action,
                pii_kinds=settings.guard_pii_kinds,
            )
        ),
        output_guard=OutputGuard(
            OutputGuardConfig(
                pii_action=settings.guard_output_pii_action,
                pii_kinds=settings.guard_pii_kinds,
                canaries=settings.guard_output_canaries,
            )
        ),
        output_safety=build_output_safety(settings, safety_judge),
        retriever=retriever or build_retriever(settings),
        retrieval_top_k=settings.rag_top_k,
        retrieval_min_score=settings.rag_min_score,
        router=build_router(settings, judge),
        injection_detector=build_injection_detector(settings),
        judge_price=judge_price(settings),
        safety_price=Price(settings.jev_price_in_per_mtok, settings.jev_price_out_per_mtok),
        providers=registry,
        prices={route: model_price(settings, route) for route in ("small", "frontier")},
        max_output_tokens=settings.max_output_tokens,
        store_content=settings.trace_store_content,
    )
