"""Time to the first streamed token, STREAM_MODE=buffered against live. Makes REAL model calls.

It refuses to run unless the shell sets ALLOW_LIVE_CALLS=1 for this invocation (do not put it in
.env). Costs money for paid models: every request is capped at --max-tokens (at most 300) and
there are `2 modes x prompts x repeats` of them, 12 with the defaults.

    PowerShell:  $env:ALLOW_LIVE_CALLS = "1"; uv run python -m scripts.stream_latency
    bash:        ALLOW_LIVE_CALLS=1 uv run python -m scripts.stream_latency --repeats 2

Two gateways are started in this process, on free local ports and with a throwaway trace
database, using the providers and keys of `.env` (never printed). Each request is sent as a
streaming chat completion with httpx and timed up to the first non-empty piece of text and up
to `[DONE]`. Which route a request takes depends on ROUTER_MODE; the route is part of the result.
"""

import argparse
import json
import os
import socket
import statistics
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from pathlib import Path

import httpx
import uvicorn

from gateway.app import create_app
from gateway.settings import Settings

MAX_TOKENS_CAP = 300
PROMPTS = (
    ("short", "Say hello and tell me what an API gateway does, in two sentences."),
    (
        "long",
        "Explain in about 120 words how a hash map handles collisions, "
        "and mention two ways to resolve them.",
    ),
)
EXIT_OK, EXIT_REFUSED = 0, 2


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Gateway:
    """A gateway on a free port, run in a thread of this process."""

    def __init__(self, mode: str, database: Path) -> None:
        settings = Settings(
            stream_mode=mode,
            database_url=f"sqlite:///{database.as_posix()}",
            web_ui_enabled=False,
        )
        keys = settings.client_keys()
        if not keys:
            raise SystemExit("no gateway key configured (GATEWAY_API_KEY)")
        self.auth = {"Authorization": f"Bearer {next(iter(keys.values()))}"}
        self.port = free_port()
        self._server = uvicorn.Server(
            uvicorn.Config(
                create_app(settings), host="127.0.0.1", port=self.port, log_level="warning"
            )
        )
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def __enter__(self) -> "Gateway":
        self._thread.start()
        deadline = time.monotonic() + 15
        while not self._server.started:
            if time.monotonic() > deadline:
                raise SystemExit("the local gateway did not start")
            time.sleep(0.05)
        return self

    def __exit__(self, *exc: object) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1/chat/completions"


def timed_request(gateway: Gateway, prompt: str, max_tokens: int) -> dict:
    body = {
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "stream": True,
    }
    start = time.perf_counter()
    first = None
    pieces = 0
    text = ""
    with httpx.Client(timeout=60) as client:
        with client.stream("POST", gateway.url, json=body, headers=gateway.auth) as response:
            if response.status_code != 200:
                return {"status": response.status_code}
            headers_ms = (time.perf_counter() - start) * 1000
            route = response.headers.get("x-llmops-route")
            for line in response.iter_lines():
                if not line.startswith("data:") or line.strip() == "data: [DONE]":
                    continue
                chunk = json.loads(line[5:])
                for choice in chunk.get("choices") or []:
                    piece = (choice.get("delta") or {}).get("content")
                    if piece:
                        if first is None:
                            first = time.perf_counter() - start
                        pieces += 1
                        text += piece
    return {
        "status": 200,
        "route": route,
        "headers_ms": headers_ms,
        "first_ms": None if first is None else first * 1000,
        "total_ms": (time.perf_counter() - start) * 1000,
        "pieces": pieces,
        "chars": len(text),
    }


def measure(repeats: int, max_tokens: int) -> list[dict]:
    rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="llmops-latency-") as folder:
        for mode in ("buffered", "live"):
            with Gateway(mode, Path(folder) / f"{mode}.sqlite3") as gateway:
                for name, prompt in PROMPTS:
                    for _ in range(repeats):
                        result = timed_request(gateway, prompt, max_tokens)
                        rows.append({"mode": mode, "prompt": name, **result})
    return rows


def median(values: Sequence[float]) -> str:
    return f"{statistics.median(values):.0f}" if values else "-"


def render(rows: list[dict]) -> str:
    lines = [
        "milliseconds, median of n requests; `headers` = until the response headers arrived",
        "",
        "| prompt | mode | n | route | headers | first text | whole answer | pieces |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for prompt, _ in PROMPTS:
        for mode in ("buffered", "live"):
            ok = [
                r
                for r in rows
                if r["mode"] == mode and r["prompt"] == prompt and r["status"] == 200
            ]
            routes = sorted({str(r["route"]) for r in ok})
            lines.append(
                f"| {prompt} | {mode} | {len(ok)} | {'/'.join(routes) or '-'} "
                f"| {median([r['headers_ms'] for r in ok])} "
                f"| {median([r['first_ms'] for r in ok if r['first_ms'] is not None])} "
                f"| {median([r['total_ms'] for r in ok])} "
                f"| {median([r['pieces'] for r in ok])} |"
            )
    failed = [r for r in rows if r["status"] != 200]
    if failed:
        lines.append(f"\nfailed requests: {[r['status'] for r in failed]}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--max-tokens", type=int, default=200)
    args = parser.parse_args(argv)
    if os.environ.get("ALLOW_LIVE_CALLS") != "1":
        print("Refusing to run: set ALLOW_LIVE_CALLS=1 for this invocation.", file=sys.stderr)
        return EXIT_REFUSED
    if not (1 <= args.repeats <= 10) or not (1 <= args.max_tokens <= MAX_TOKENS_CAP):
        print(f"--repeats must be 1-10 and --max-tokens 1-{MAX_TOKENS_CAP}.", file=sys.stderr)
        return EXIT_REFUSED

    rows = measure(args.repeats, args.max_tokens)
    print(render(rows))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
