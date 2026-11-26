"""Server-sent events in the OpenAI streaming shape.

The gateway has the whole answer before the first chunk is sent: the output guard must see all
of it (a card number split over two chunks cannot be recalled), and a failed provider must be
replaced before anything reaches the client. So streaming here is for client compatibility; it
does not shorten the wait for the first token.
"""

import json
import re
from collections.abc import Iterator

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

    def event(choices: list[dict], **extra: object) -> str:
        body = {
            "id": response_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": choices,
            **extra,
        }
        # ASCII output: a client that splits on Unicode line separators cannot be confused.
        return f"data: {json.dumps(body)}\n\n"

    def choice(delta: dict, reason: str | None = None) -> list[dict]:
        return [{"index": 0, "delta": delta, "finish_reason": reason}]

    yield event(choice({"role": "assistant", "content": ""}))
    for piece in split_for_stream(content):
        yield event(choice({"content": piece}))
    yield event(choice({}, finish_reason))
    if usage is not None:
        yield event([], usage=usage)
    yield "data: [DONE]\n\n"
