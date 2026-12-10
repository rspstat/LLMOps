import asyncio

import httpx

from scripts import serving_bench


def client_with(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url="http://localhost:8001/v1/", transport=httpx.MockTransport(handler)
    )


def test_it_keeps_the_asked_number_in_flight_and_counts_tokens_and_failures():
    in_flight, most, paths = 0, 0, set()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal in_flight, most
        paths.add(request.url.path)
        in_flight += 1
        most = max(most, in_flight)
        await asyncio.sleep(0.01)
        in_flight -= 1
        if b"broken" in request.content:
            return httpx.Response(500)
        return httpx.Response(200, json={"usage": {"completion_tokens": 5}})

    async def go():
        async with client_with(handler) as client:
            prompts = ["fine"] * 7 + ["broken"]
            return await serving_bench.measure(client, "m", prompts, 3, 16)

    result = asyncio.run(go())

    assert paths == {"/v1/chat/completions"}
    assert most == 3
    assert (result["requests"], result["failed"], result["completion_tokens"]) == (8, 1, 35)
    assert result["output_tokens_per_second"] > 0
    assert result["latency_ms"]["p95"] >= result["latency_ms"]["p50"] > 0


def test_an_address_elsewhere_is_refused_before_anything_is_sent(monkeypatch, capsys):
    def no_network(*args, **kwargs):
        raise AssertionError("nothing may be sent")

    monkeypatch.setattr(serving_bench.httpx, "AsyncClient", no_network)

    code = serving_bench.main(["--base-url", "https://api.example.com/v1", "--model", "m"])

    assert code == serving_bench.EXIT_REFUSED
    assert "this machine" in capsys.readouterr().err
