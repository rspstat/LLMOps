"""Server-sent events in the OpenAI streaming shape.

`sse_events` (STREAM_MODE=buffered) has the whole answer before the first chunk is sent: the
output guard sees all of it and a failed provider is replaced before anything reaches the client.
That is streaming for client compatibility; it does not shorten the wait for the first token.
`SseWriter` formats the same events one at a time for STREAM_MODE=live (gateway/live_stream.py).
"""

import json
import re
from collections.abc import Iterator

from gateway.schemas import error_body

CHUNK_CHARS = 24
_WORDS = re.compile(r"\s*\S+\s*|\s+")


def split_for_stream(content: str, size: int = CHUNK_CHARS) -> list[str]:
    """Pieces of at most `size` characters, broken between words where possible.

    Joined together they are exactly `content`.
    """
    chunks: list[str] = []
    current = ""
    for word in _WORDS.findall(content):
        while len(word) > size:  # no space to break at (long token, or Japanese-style text)
            if current:
                chunks.append(current)
                current = ""
            chunks.append(word[:size])
            word = word[size:]
        if len(current) + len(word) > size:
            chunks.append(current)
            current = ""
        current += word
    if current:
        chunks.append(current)
    return chunks


class SseWriter:
    """`data:` lines for one streamed answer, built one event at a time."""

    def __init__(self, response_id: str, created: int, model: str) -> None:
        self._response_id = response_id
        self._created = created
        self._model = model

    def _event(self, choices: list[dict], **extra: object) -> str:
        body = {
            "id": self._response_id,
            "object": "chat.completion.chunk",
            "created": self._created,
            "model": self._model,
            "choices": choices,
            **extra,
        }
        # ASCII output: a client that splits on Unicode line separators cannot be confused.
        return f"data: {json.dumps(body)}\n\n"

    @staticmethod
    def _choice(delta: dict, reason: str | None = None) -> list[dict]:
        return [{"index": 0, "delta": delta, "finish_reason": reason}]

    def role(self) -> str:
        return self._event(self._choice({"role": "assistant", "content": ""}))

    def content(self, piece: str) -> str:
        return self._event(self._choice({"content": piece}))

    def finish(self, reason: str) -> str:
        return self._event(self._choice({}, reason))

    def usage(self, usage: dict[str, int]) -> str:
        return self._event([], usage=usage)

    @staticmethod
    def error(message: str, code: str) -> str:
        """The answer broke off after text was sent: an HTTP status can no longer say so."""
        return f"data: {json.dumps(error_body(message, 'upstream_error', code))}\n\n"

    @staticmethod
    def done() -> str:
        return "data: [DONE]\n\n"


def sse_events(
    *,
    response_id: str,
    created: int,
    model: str,
    content: str,
    finish_reason: str,
    usage: dict[str, int] | None = None,
) -> Iterator[str]:
    """`data:` lines for one answer: the role, the text in pieces, the finish reason, optionally
    the usage (as OpenAI does for `stream_options.include_usage`), then `[DONE]`."""
    writer = SseWriter(response_id, created, model)
    yield writer.role()
    for piece in split_for_stream(content):
        yield writer.content(piece)
    yield writer.finish(finish_reason)
    if usage is not None:
        yield writer.usage(usage)
    yield writer.done()
