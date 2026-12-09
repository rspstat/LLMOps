from collections.abc import AsyncIterator

from providers.base import (
    CHARS_PER_TOKEN,
    ProviderError,
    ProviderRequest,
    ProviderResponse,
    StreamDelta,
    StreamDone,
    estimate_tokens,
)

_ECHO_LIMIT = 80


class MockProvider:
    """Deterministic offline provider: echoes the last user message. Never touches the network.

    Pass `fail=True` to simulate an outage, which exercises the failover path.
    """

    def __init__(
        self,
        name: str = "mock",
        *,
        fail: bool = False,
        stream_piece_chars: int = 6,
        fail_after_pieces: int | None = None,
    ) -> None:
        self.name = name
        self.fail = fail
        self.calls = 0
        # `stream` hands the same text over in pieces of this size. `fail_after_pieces` makes it
        # break after that many pieces, to exercise a failure when part of the answer is out.
        self.stream_piece_chars = stream_piece_chars
        self.fail_after_pieces = fail_after_pieces

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        self.calls += 1
        if self.fail:
            raise ProviderError(f"{self.name}: simulated outage")

        last_user = next((m.content for m in reversed(request.messages) if m.role == "user"), "")
        content = f"[{self.name}] {last_user[:_ECHO_LIMIT]}"
        completion_tokens = estimate_tokens(content)
        finish_reason = "stop"
        if completion_tokens > request.max_tokens:
            content = content[: request.max_tokens * CHARS_PER_TOKEN]
            completion_tokens = request.max_tokens
            finish_reason = "length"

        return ProviderResponse(
            content=content,
            model=self.name,
            prompt_tokens=sum(estimate_tokens(m.content) for m in request.messages),
            completion_tokens=completion_tokens,
            finish_reason=finish_reason,
        )

    async def stream(self, request: ProviderRequest) -> AsyncIterator[StreamDelta | StreamDone]:
        response = await self.complete(request)
        size = self.stream_piece_chars
        pieces = [response.content[i : i + size] for i in range(0, len(response.content), size)]
        for number, piece in enumerate(pieces or [""], start=1):
            if self.fail_after_pieces is not None and number > self.fail_after_pieces:
                raise ProviderError(f"{self.name}: simulated failure while streaming")
            yield StreamDelta(piece, response.model)
        yield StreamDone(
            response.model,
            response.prompt_tokens,
            response.completion_tokens,
            response.finish_reason,
        )
