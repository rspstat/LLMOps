import asyncio

import httpx

from gateway.trace import SqliteTraceStore, TraceRecorder
from providers.base import ChatMessage, ProviderError, ProviderRequest, StreamDelta
from providers.openai_compat import OpenAICompatProvider
from scripts.load_test import (
    MIX,
    check_traces,
    inside_gateway_ms,
    model_attempts,
    upstream_app,
)


def event(seq, stage, at="2026-12-10T00:00:00.000000+00:00"):
    return (seq, stage, at)


def answered(request_id, kind="plain"):
    return {"request_id": request_id, "kind": kind, "ok": True}


def test_the_mix_is_ten_requests_with_every_kind():
    assert len(MIX) == 10 and set(MIX) == {"plain", "pii", "injection", "stream"}


def test_a_request_with_its_events_has_no_problem():
    stages = {"a": [event(0, "guard"), event(1, "router"), event(2, "provider")]}
    blocked = {"b": [event(0, "guard")]}
    results = [answered("a"), answered("b", "injection"), {"kind": "plain", "ok": False}]
    assert check_traces({**stages, **blocked}, results) == []


def test_missing_stages_and_broken_numbering_are_reported():
    stages = {
        "a": [event(0, "guard"), event(1, "router")],
        "b": [event(0, "guard"), event(1, "router"), event(3, "provider")],
    }
    problems = check_traces(stages, [answered("a"), answered("b"), answered("lost")])
    assert [p.split(":")[0] for p in problems] == ["a", "b", "lost"]


def test_time_inside_the_gateway_is_first_to_last_event():
    stages = {
        "a": [
            event(0, "guard", "2026-12-10T00:00:00.000000+00:00"),
            event(1, "provider", "2026-12-10T00:00:00.250000+00:00"),
        ]
    }
    results = [answered("a"), answered("b", "injection")]
    assert inside_gateway_ms(stages, results) == [250.0]


def test_the_stand_in_server_answers_the_real_adapter_and_fails_only_the_small_route():
    app = upstream_app(delay_ms=0, fail_percent=10)

    def model(route):
        return OpenAICompatProvider(
            route,
            base_url=f"http://stub.invalid/{route}/v1",
            model="m",
            transport=httpx.ASGITransport(app=app),
        )

    request = ProviderRequest(messages=(ChatMessage("user", "hi"),), max_tokens=8)

    async def failures(route):
        failed = 0
        for _ in range(100):
            try:
                await model(route).complete(request)
            except ProviderError:
                failed += 1
        return failed

    async def streamed():
        return [item async for item in model("frontier").stream(request)]

    assert asyncio.run(failures("small")) == 10
    assert asyncio.run(failures("frontier")) == 0
    *pieces, done = asyncio.run(streamed())
    assert "".join(p.text for p in pieces if isinstance(p, StreamDelta)) == "A short answer."
    assert (done.prompt_tokens, done.completion_tokens) == (12, 3)


def test_model_calls_are_counted_by_how_they_went(tmp_path):
    store = SqliteTraceStore(tmp_path / "t.sqlite3")
    recorder = TraceRecorder("a")
    for decision in ("error", "skipped", "ok", "skipped"):
        recorder.record("provider", decision)
    recorder.record("router", "small")
    store.write_many(recorder.events)
    attempts = model_attempts(f"sqlite:///{(tmp_path / 't.sqlite3').as_posix()}")
    assert (attempts["ok"], attempts["error"], attempts["skipped"]) == (1, 1, 2)
