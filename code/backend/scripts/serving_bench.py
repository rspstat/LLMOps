"""How a self-served model keeps up when several requests arrive at once.

    uv run python -m scripts.serving_bench --base-url http://127.0.0.1:8001/v1 \
        --model Qwen/Qwen2.5-1.5B-Instruct

Sends the same prompts of the routing dataset to an OpenAI-compatible server at each concurrency
level and prints requests and output tokens per second, and the time one request took (waiting
included). Only a server on this machine is accepted, so a billed API cannot be reached by mistake.
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

import httpx

from evals.metrics import percentile
from evals.resmall import is_loopback
from evals.schema import load_items

DATASET = Path(__file__).resolve().parents[1] / "evals" / "datasets" / "routing_v2_dev.jsonl"
WARM_UP = 4  # the first requests of a server are slow and would count against level one
EXIT_REFUSED = 2


async def one(client: httpx.AsyncClient, model: str, prompt: str, max_tokens: int) -> dict:
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
    }
    start = time.perf_counter()
    try:
        response = await client.post("chat/completions", json=body)
        response.raise_for_status()
        tokens = response.json()["usage"]["completion_tokens"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        return {"error": type(exc).__name__}
    return {"seconds": time.perf_counter() - start, "tokens": tokens}


async def measure(
    client: httpx.AsyncClient, model: str, prompts: list[str], concurrency: int, max_tokens: int
) -> dict:
    """Every prompt once, `concurrency` of them in flight at a time."""
    gate = asyncio.Semaphore(concurrency)

    async def limited(prompt: str) -> dict:
        async with gate:
            return await one(client, model, prompt, max_tokens)

    start = time.perf_counter()
    results = await asyncio.gather(*(limited(prompt) for prompt in prompts))
    elapsed = time.perf_counter() - start
    done = [r for r in results if "error" not in r]
    latencies = [r["seconds"] * 1000 for r in done]
    tokens = sum(r["tokens"] for r in done)
    return {
        "concurrency": concurrency,
        "requests": len(results),
        "failed": len(results) - len(done),
        "seconds": round(elapsed, 1),
        "requests_per_second": round(len(done) / elapsed, 2),
        "completion_tokens": tokens,
        "output_tokens_per_second": round(tokens / elapsed, 1),
        "latency_ms": {
            "p50": round(percentile(latencies, 50)),
            "p95": round(percentile(latencies, 95)),
        },
    }


async def run(
    base_url: str, model: str, prompts: list[str], levels: list[int], max_tokens: int
) -> list[dict]:
    limits = httpx.Limits(max_connections=max(levels))
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/") + "/", timeout=600, limits=limits, trust_env=False
    ) as client:
        await measure(client, model, prompts[:WARM_UP], 1, max_tokens)
        return [await measure(client, model, prompts, level, max_tokens) for level in levels]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8001/v1")
    parser.add_argument("--model", required=True, help="model name the local server expects")
    parser.add_argument("--requests", type=int, default=128, help="prompts sent at every level")
    parser.add_argument("--concurrency", default="1,4,16,32", help="comma-separated levels")
    parser.add_argument("--max-tokens", type=int, default=64)
    parser.add_argument("--prompt", help="send this every time instead (for long answers)")
    args = parser.parse_args(argv)
    if not is_loopback(args.base_url):
        print("error: only a server on this machine (localhost / 127.0.0.1)", file=sys.stderr)
        return EXIT_REFUSED
    if args.prompt:
        prompts = [args.prompt] * args.requests
    else:
        prompts = [item.prompt for item in load_items(DATASET)[: args.requests]]
    levels = [int(level) for level in args.concurrency.split(",")]
    results = asyncio.run(run(args.base_url, args.model, prompts, levels, args.max_tokens))
    print(json.dumps(results, indent=1))
    return 0 if not any(r["failed"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
