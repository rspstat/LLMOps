from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class ChatMessage:
    role: str
    content: str


@dataclass(frozen=True, slots=True)
class ProviderRequest:
    messages: tuple[ChatMessage, ...]
    max_tokens: int
    temperature: float | None = None


@dataclass(frozen=True, slots=True)
class ProviderResponse:
    content: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: str = "stop"


@dataclass(frozen=True, slots=True)
class StreamDelta:
    """A piece of the answer, as the model produces it. `model` is what the server reports."""

    text: str
    model: str = ""


@dataclass(frozen=True, slots=True)
class StreamDone:
    """The last item of a stream: how it ended and what it cost in tokens."""

    model: str
    prompt_tokens: int
    completion_tokens: int
    finish_reason: str = "stop"


class ProviderError(Exception):
    """Any failure to obtain a completion (network, HTTP status, malformed payload)."""

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status  # the HTTP status, when the server answered with an error one


CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """Rough token count, used by the mock and when a server omits `usage`."""
    return max(1, len(text) // CHARS_PER_TOKEN)


@runtime_checkable
class Provider(Protocol):
    """Common interface every model backend (mock, SLM, frontier API, Jev) implements.

    Latency is measured by the caller, so each attempt, including fallbacks, is timed the same way.
    """

    name: str

    async def complete(self, request: ProviderRequest) -> ProviderResponse: ...


@runtime_checkable
class StreamingProvider(Protocol):
    """A provider that can hand over the answer while it is still being written.

    `stream` yields `StreamDelta`s and ends with exactly one `StreamDone`. A failure before the
    first delta (connection, HTTP status) raises `ProviderError` when the first item is awaited,
    so the caller can still try another provider; a failure after it raises the same error
    mid-stream, when nothing can be taken back.
    """

    name: str

    def stream(self, request: ProviderRequest) -> AsyncIterator[StreamDelta | StreamDone]: ...
