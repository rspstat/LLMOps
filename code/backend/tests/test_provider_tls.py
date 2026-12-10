"""Calling a model must not rebuild the TLS settings each time.

httpx reads the whole certificate bundle for every client it is not given a context for, on the
event loop: about 200 ms on Windows and 5 ms in the container, in front of every model call.
"""

import asyncio
import ssl

import httpx

from providers.base import ChatMessage, ProviderRequest
from providers.decision import ChoiceQuestion
from providers.jev import JevProvider
from providers.openai_compat import OpenAICompatProvider


async def answered(transport, request: httpx.Request) -> httpx.Response:
    if request.url.path.endswith("systemone"):
        answer = {"type": "choice", "choice": "easy", "probabilities": {"easy": 0.9, "hard": 0.1}}
        return httpx.Response(200, json={"answers": {"difficulty": answer}})
    choice = {"message": {"content": "hi"}, "finish_reason": "stop"}
    return httpx.Response(200, json={"choices": [choice]})


def test_the_certificate_bundle_is_read_at_most_once_for_many_calls(monkeypatch):
    # The real transport is built (that is where the context is made); only sending is faked.
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answered)
    built = []
    real = ssl.create_default_context

    def counting(*args, **kwargs):
        built.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ssl, "create_default_context", counting)
    model = OpenAICompatProvider("slm", base_url="https://models.invalid/v1", model="m")
    judge = JevProvider(url="https://judge.invalid/v1/systemone", model="j", api_key="k")
    request = ProviderRequest(messages=(ChatMessage(role="user", content="hello"),), max_tokens=8)
    question = ChoiceQuestion(
        key="difficulty", instructions="?", criteria={"easy": "short", "hard": "long"}
    )

    async def calls():
        for _ in range(3):
            await model.complete(request)
            async for _item in model.stream(request):
                pass
            await judge.decide("state", question)

    asyncio.run(calls())

    assert len(built) <= 1, f"the context was built {len(built)} times for 9 calls"
