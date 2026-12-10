import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from gateway.app import create_app
from gateway.settings import Settings
from gateway.wiring import build_pipeline, build_router
from providers.base import ChatMessage, ProviderError, ProviderRequest
from providers.breaker import BreakerConfig, Breakers, CircuitBreaker, GuardedJudge
from providers.jev import JevProvider
from providers.mock import MockProvider
from providers.mock_decision import MockDecisionProvider
from providers.openai_compat import OpenAICompatProvider
from providers.registry import ProviderRegistry
from router.policy import build_state, get_policy

URL = "/v1/chat/completions"
REQUEST = ProviderRequest(messages=(ChatMessage("user", "hi"),), max_tokens=8)


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def breaker(failures: int = 3, cooldown_s: float = 30.0) -> tuple[CircuitBreaker, Clock]:
    clock = Clock()
    return CircuitBreaker("m", BreakerConfig(failures, cooldown_s), clock), clock


def fail(target: CircuitBreaker, times: int = 1, error: BaseException | None = None) -> None:
    for _ in range(times):
        target.begin()
        target.failed(error)


# --- the breaker itself ---------------------------------------------------------------------


def test_it_opens_only_after_enough_failures_in_a_row():
    b, _ = breaker(failures=3)
    fail(b, 2)
    assert not b.is_open()
    b.begin()
    b.succeeded()  # the count starts over
    fail(b, 2)
    assert not b.is_open()
    fail(b)
    assert b.is_open()


def test_after_the_cooldown_one_request_probes_and_success_closes_it():
    b, clock = breaker(cooldown_s=30)
    fail(b, 3)
    clock.now += 29.9
    assert b.is_open()
    clock.now += 0.2
    assert not b.is_open()  # one may try
    b.begin()
    assert b.is_open()  # and only that one
    b.succeeded()
    assert not b.is_open()
    fail(b, 2)
    assert not b.is_open()  # a closed breaker counts from zero again


def test_a_failed_probe_waits_a_whole_cooldown_again():
    b, clock = breaker(cooldown_s=30)
    fail(b, 3)
    clock.now += 31
    fail(b)
    assert b.is_open()
    clock.now += 29
    assert b.is_open()
    clock.now += 2
    assert not b.is_open()


def test_an_abandoned_probe_lets_another_request_probe():
    b, clock = breaker()
    fail(b, 3)
    clock.now += 31
    b.begin()
    b.abandoned()
    assert not b.is_open()


@pytest.mark.parametrize("status", [400, 413, 415, 422])
def test_a_request_the_server_refuses_says_nothing_bad_about_the_server(status):
    b, _ = breaker(failures=3)
    fail(b, 2)
    fail(b, error=ProviderError("refused", status=status))  # the server is up: count starts over
    fail(b, 2)
    assert not b.is_open()
    fail(b, 10, ProviderError("refused", status=status))
    assert not b.is_open()


@pytest.mark.parametrize("status", [None, 401, 403, 404, 408, 429, 500, 503])
def test_errors_that_say_the_server_is_unusable_count(status):
    b, _ = breaker(failures=3)
    fail(b, 3, ProviderError("down", status=status))
    assert b.is_open()


def test_zero_failures_means_it_never_opens():
    b, _ = breaker(failures=0)
    fail(b, 100)
    assert not b.is_open()


def test_each_upstream_has_its_own_breaker():
    breakers = Breakers(BreakerConfig(failures=1))
    small, frontier = MockProvider("small"), MockProvider("frontier")
    breakers.of(small).failed()
    assert breakers.of(small).is_open() and not breakers.of(frontier).is_open()


def refusing(status: int) -> httpx.MockTransport:
    return httpx.MockTransport(lambda request: httpx.Response(status, text="no"))


@pytest.mark.parametrize("status", [400, 503])
def test_the_adapters_say_which_status_the_server_answered_with(status):
    chat = OpenAICompatProvider("m", base_url="http://x/v1", model="m", transport=refusing(status))
    jev = JevProvider("j", url="http://x", model="j", api_key="k", transport=refusing(status))
    policy = get_policy("v2a")

    async def streamed() -> None:
        await anext(chat.stream(REQUEST))

    for call in (
        chat.complete(REQUEST),
        streamed(),
        jev.decide(build_state("hi", policy), policy.question),
    ):
        with pytest.raises(ProviderError) as caught:
            asyncio.run(call)
        assert caught.value.status == status


# --- through the gateway --------------------------------------------------------------------


def chat_body(**extra) -> dict:
    return {"messages": [{"role": "user", "content": "hello"}], **extra}  # routed to small


def client_with(settings, trace_store, small, frontier, clock=None, **overrides) -> TestClient:
    overrides = {"breaker_failures": 3, **overrides}
    settings = Settings(_env_file=None, **{**settings.model_dump(), **overrides})
    providers = ProviderRegistry(routes={"small": small, "frontier": frontier})
    app = create_app(settings, trace_store=trace_store, providers=providers)
    if clock is not None:
        config = BreakerConfig(settings.breaker_failures, settings.breaker_cooldown_s)
        app.state.pipeline = build_pipeline(settings, providers, breakers=Breakers(config, clock))
    return TestClient(app)


def attempts(trace_store, response) -> list[tuple[str, str]]:
    events = trace_store.get(response.headers["X-Request-ID"])
    return [(e.detail["provider"], e.decision) for e in events if e.stage == "provider"]


def test_a_model_that_keeps_failing_is_passed_over(settings, trace_store, auth_headers):
    small, frontier = MockProvider("small", fail=True), MockProvider("frontier")
    client = client_with(settings, trace_store, small, frontier)

    responses = [client.post(URL, json=chat_body(), headers=auth_headers) for _ in range(5)]

    assert [r.status_code for r in responses] == [200] * 5
    assert small.calls == 3 and frontier.calls == 5
    assert attempts(trace_store, responses[0]) == [("small", "error"), ("frontier", "ok")]
    assert attempts(trace_store, responses[3]) == [("small", "skipped"), ("frontier", "ok")]
    # Still what it was: the router chose small and another model answered.
    assert responses[3].headers["X-LLMOps-Route"] == "small"
    assert responses[3].headers["X-LLMOps-Fallback"] == "true"
    skipped = trace_store.get(responses[3].headers["X-Request-ID"])[2]
    assert skipped.detail == {"provider": "small", "route": "small", "reason": "circuit_open"}
    assert skipped.cost_usd is None and skipped.latency_ms is None


def test_a_passed_over_model_is_still_asked_when_the_others_fail(
    settings, trace_store, auth_headers
):
    small, frontier = MockProvider("small", fail=True), MockProvider("frontier")
    client = client_with(settings, trace_store, small, frontier)
    for _ in range(3):
        client.post(URL, json=chat_body(), headers=auth_headers)

    small.fail, frontier.fail = False, True  # small is back before the cooldown is over
    response = client.post(URL, json=chat_body(), headers=auth_headers)

    assert response.status_code == 200
    assert response.headers["X-LLMOps-Fallback"] == "false"  # the chosen model answered
    assert attempts(trace_store, response) == [
        ("small", "skipped"),
        ("frontier", "error"),
        ("small", "ok"),
    ]
    frontier.fail = False
    again = client.post(URL, json=chat_body(), headers=auth_headers)
    assert attempts(trace_store, again) == [("small", "ok")]  # that answer closed the breaker


def test_with_every_model_down_each_is_still_tried(settings, trace_store, auth_headers):
    small, frontier = MockProvider("small", fail=True), MockProvider("frontier", fail=True)
    client = client_with(settings, trace_store, small, frontier)

    responses = [client.post(URL, json=chat_body(), headers=auth_headers) for _ in range(6)]

    assert [r.status_code for r in responses] == [502] * 6
    assert small.calls == 6 and frontier.calls == 6
    assert attempts(trace_store, responses[-1]) == [("small", "error"), ("frontier", "error")]


def test_after_the_cooldown_the_model_is_tried_again(settings, trace_store, auth_headers):
    clock = Clock()
    small, frontier = MockProvider("small", fail=True), MockProvider("frontier")
    client = client_with(settings, trace_store, small, frontier, clock)
    for _ in range(4):
        client.post(URL, json=chat_body(), headers=auth_headers)
    assert small.calls == 3

    clock.now += 31
    client.post(URL, json=chat_body(), headers=auth_headers)  # the probe, still failing
    client.post(URL, json=chat_body(), headers=auth_headers)
    assert small.calls == 4

    clock.now += 31
    small.fail = False
    responses = [client.post(URL, json=chat_body(), headers=auth_headers) for _ in range(2)]
    assert small.calls == 6
    assert [r.json()["model"] for r in responses] == ["small", "small"]


def test_zero_turns_the_breaker_off(settings, trace_store, auth_headers):
    small = MockProvider("small", fail=True)
    client = client_with(settings, trace_store, small, MockProvider("frontier"), breaker_failures=0)
    for _ in range(8):
        client.post(URL, json=chat_body(), headers=auth_headers)
    assert small.calls == 8


@pytest.mark.parametrize("break_after", [None, 1], ids=["before-first-piece", "mid-stream"])
def test_live_streams_count_their_failures_too(settings, trace_store, auth_headers, break_after):
    small = (
        MockProvider("small", fail=True)
        if break_after is None
        else MockProvider("small", fail_after_pieces=break_after, stream_piece_chars=2)
    )
    frontier = MockProvider("frontier")
    client = client_with(settings, trace_store, small, frontier, stream_mode="live")

    for _ in range(3):
        client.post(URL, json=chat_body(stream=True), headers=auth_headers)
    response = client.post(URL, json=chat_body(stream=True), headers=auth_headers)

    assert small.calls == 3
    assert attempts(trace_store, response) == [("small", "skipped"), ("frontier", "ok")]


def test_a_finished_live_stream_resets_the_count(settings, trace_store, auth_headers):
    small = MockProvider("small")
    client = client_with(settings, trace_store, small, MockProvider("frontier"), stream_mode="live")
    for broken in (True, True, False, True, True):
        small.fail = broken
        client.post(URL, json=chat_body(stream=True), headers=auth_headers)
    small.fail = False

    response = client.post(URL, json=chat_body(stream=True), headers=auth_headers)

    assert attempts(trace_store, response) == [("small", "ok")]  # never three in a row


# --- the routing judge ----------------------------------------------------------------------


class DownJudge:
    name = "down-judge"

    def __init__(self) -> None:
        self.calls = 0

    async def decide(self, state, question):
        self.calls += 1
        raise ProviderError("down-judge: request failed (ReadTimeout)")


def test_a_judge_that_keeps_failing_is_not_asked_and_the_rules_decide():
    judge = DownJudge()
    router = build_router(
        Settings(
            _env_file=None,
            router_mode="hybrid",
            judge_provider="jev",
            jev_api_key="k",
            breaker_failures=3,
        ),
        judge,
    )

    decisions = [asyncio.run(router.route("hello")) for _ in range(5)]

    assert judge.calls == 3
    assert {d.route for d in decisions} == {decisions[0].route}
    assert [d.judge.ok for d in decisions] == [False] * 5
    assert "circuit open" in decisions[-1].judge.error
    assert decisions[-1].judge.provider == "down-judge"


@pytest.mark.parametrize(
    ("overrides", "guarded"),
    [
        ({"judge_provider": "jev", "jev_api_key": "k"}, True),
        ({"judge_provider": "jev", "jev_api_key": "k", "breaker_failures": 0}, False),
        ({"judge_provider": "mock"}, False),  # inside this process: nothing to wait for
    ],
)
def test_only_a_judge_reached_over_the_network_is_guarded(overrides, guarded):
    settings = Settings(_env_file=None, router_mode="hybrid", **overrides)
    router = build_router(settings, MockDecisionProvider("judge"))
    assert isinstance(router.judge, GuardedJudge) is guarded


def test_a_cancelled_judge_call_is_not_counted():
    class SlowJudge:
        name = "slow"

        async def decide(self, state, question):
            await asyncio.sleep(60)

    b, clock = breaker(failures=1)
    guarded = GuardedJudge(SlowJudge(), b)

    async def cancelled() -> None:
        task = asyncio.create_task(guarded.decide("s", None))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancelled())
    assert not b.is_open()
