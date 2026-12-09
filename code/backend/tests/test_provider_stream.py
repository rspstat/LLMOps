import json

import httpx
import pytest

from providers.base import (
    ChatMessage,
    ProviderError,
    ProviderRequest,
    StreamDelta,
    StreamDone,
    StreamingProvider,
)
from providers.mock import MockProvider
from providers.openai_compat import OpenAICompatProvider

REQUEST = ProviderRequest(
    messages=(ChatMessage("system", "be brief"), ChatMessage("user", "hi there")),
    max_tokens=16,
    temperature=0.2,
)


def sse(*chunks: dict | str) -> httpx.Response:
    lines = [c if isinstance(c, str) else json.dumps(c) for c in chunks]
    body = "".join(f"data: {line}\n\n" for line in lines)
    return httpx.Response(200, content=body.encode(), headers={"content-type": "text/event-stream"})


def delta(text: str, model: str = "served-model") -> dict:
    return {"model": model, "choices": [{"index": 0, "delta": {"content": text}}]}


def provider_for(handler, **kwargs) -> OpenAICompatProvider:
    options = {"base_url": "http://slm.test/v1", "model": "tiny", "api_key": "secret-key-123"}
    options.update(kwargs)
    return OpenAICompatProvider("slm", transport=httpx.MockTransport(handler), **options)


async def collect(provider, request=REQUEST):
    return [item async for item in provider.stream(request)]


def test_both_providers_can_stream():
    assert isinstance(MockProvider("m"), StreamingProvider)
    assert isinstance(provider_for(lambda r: sse("[DONE]")), StreamingProvider)


@pytest.mark.anyio
async def test_pieces_arrive_in_order_with_the_usage_from_the_last_chunk():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return sse(
            {"model": "served-model", "choices": [{"delta": {"role": "assistant", "content": ""}}]},
            delta("Hel"),
            delta("lo"),
            {"model": "served-model", "choices": [{"delta": {}, "finish_reason": "length"}]},
            {
                "model": "served-model",
                "choices": [],
                "usage": {"prompt_tokens": 7, "completion_tokens": 3},
            },
            "[DONE]",
        )

    items = await collect(provider_for(handler))

    assert items == [
        StreamDelta("Hel", "served-model"),
        StreamDelta("lo", "served-model"),
        StreamDone("served-model", 7, 3, "length"),
    ]
    assert seen["body"]["stream"] is True
    assert seen["body"]["stream_options"] == {"include_usage": True}
    assert seen["body"]["max_tokens"] == 16 and seen["body"]["temperature"] == 0.2


@pytest.mark.anyio
async def test_tokens_are_estimated_when_the_server_reports_no_usage():
    items = await collect(provider_for(lambda r: sse(delta("x" * 40), "[DONE]")))

    done = items[-1]
    assert isinstance(done, StreamDone)
    assert done.completion_tokens == 10 and done.prompt_tokens > 0 and done.finish_reason == "stop"


@pytest.mark.anyio
async def test_a_server_that_ignores_stream_still_works():
    body = {
        "model": "served-model",
        "choices": [{"message": {"content": "whole"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 4, "completion_tokens": 1},
    }
    items = await collect(provider_for(lambda r: httpx.Response(200, json=body)))

    assert items == [StreamDelta("whole", "served-model"), StreamDone("served-model", 4, 1, "stop")]


@pytest.mark.anyio
async def test_an_http_error_is_raised_before_the_first_item():
    provider = provider_for(lambda r: httpx.Response(503, text="overloaded"))
    with pytest.raises(ProviderError, match="HTTP 503"):
        await anext(provider.stream(REQUEST))


@pytest.mark.anyio
async def test_a_connection_failure_is_a_provider_error():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderError, match="stream failed"):
        await anext(provider_for(handler).stream(REQUEST))


@pytest.mark.anyio
async def test_the_token_parameter_is_adapted_once_and_remembered():
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "max_tokens" in body:
            return httpx.Response(400, text="use max_completion_tokens instead of max_tokens")
        return sse(delta("ok"), "[DONE]")

    provider = provider_for(handler)
    assert [type(i) for i in await collect(provider)] == [StreamDelta, StreamDone]
    assert "max_completion_tokens" in bodies[-1] and len(bodies) == 2
    await collect(provider)
    assert len(bodies) == 3  # remembered: no failed attempt this time


@pytest.mark.anyio
async def test_an_error_inside_the_stream_is_raised_after_what_came_before():
    provider = provider_for(
        lambda r: sse(delta("part"), {"error": {"message": "server fell over"}}, "[DONE]")
    )
    got = []
    with pytest.raises(ProviderError, match="server fell over"):
        async for item in provider.stream(REQUEST):
            got.append(item)
    assert got == [StreamDelta("part", "served-model")]


@pytest.mark.anyio
async def test_a_malformed_chunk_is_a_provider_error():
    provider = provider_for(lambda r: sse(delta("a"), "{not json"))
    with pytest.raises(ProviderError, match="malformed"):
        await collect(provider)


@pytest.mark.anyio
async def test_the_mock_streams_the_same_text_as_it_completes():
    mock = MockProvider("m", stream_piece_chars=4)
    items = await collect(mock)
    whole = await mock.complete(REQUEST)

    assert "".join(i.text for i in items if isinstance(i, StreamDelta)) == whole.content
    assert items[-1] == StreamDone(
        whole.model, whole.prompt_tokens, whole.completion_tokens, "stop"
    )
    assert sum(isinstance(i, StreamDelta) for i in items) > 1


@pytest.mark.anyio
async def test_the_mock_can_fail_before_or_during_a_stream():
    with pytest.raises(ProviderError):
        await anext(MockProvider("m", fail=True).stream(REQUEST))

    broken = MockProvider("m", stream_piece_chars=3, fail_after_pieces=2)
    got = []
    with pytest.raises(ProviderError, match="while streaming"):
        async for item in broken.stream(REQUEST):
            got.append(item)
    assert len(got) == 2
