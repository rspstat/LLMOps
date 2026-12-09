import asyncio
import time

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.background import BackgroundTask

from gateway.auth import require_api_key, require_budget
from gateway.dashboard import Period, load_dashboard
from gateway.live_stream import LiveStream
from gateway.pipeline import Blocked, Completed, ProviderUnavailableError
from gateway.schemas import ChatCompletionRequest, error_body
from gateway.streaming import SseWriter, sse_events
from gateway.trace import TraceRecorder, flush_trace
from gateway.trace_view import owned_by, public_event
from providers.base import ChatMessage

router = APIRouter()


def _header_token(value: object) -> str | None:
    """A printable-ASCII header value, or None if it is not one (e.g. a Korean keyword)."""
    text = str(value)
    return text if text.isascii() and text.isprintable() else None


def _route_headers(outcome: Completed | LiveStream, recorder: TraceRecorder) -> dict[str, str]:
    """What the gateway decided, for clients that cannot read the trace.

    `X-LLMOps-Route` is the router's choice; when `X-LLMOps-Fallback` is true a different
    provider answered, and the body's `model` says which. The reason keeps only the part before
    ':' (`keyword:analyze` -> `keyword`) so matched user text never reaches a header.
    `X-LLMOps-Cost-USD` is the whole request: judge call plus every provider attempt.
    `X-LLMOps-Baseline-Cost-USD` is what the answer would have cost on the frontier model alone
    (omitted when no frontier price is set), so clients can show how much routing saved.
    `X-LLMOps-PII-Masked` counts the values hidden from the models (omitted when none), and
    `X-LLMOps-Output-Guard` says what the output guard did to the answer.

    A live stream (`X-LLMOps-Stream: live`) has sent its headers before the answer is complete, so
    cost, baseline and the output-guard verdict are left out; the trace has them.
    """
    headers = {
        "X-LLMOps-Route": outcome.route.route.value,
        "X-LLMOps-Fallback": "true" if outcome.fallback_used else "false",
    }
    if outcome.pii_masked:
        headers["X-LLMOps-PII-Masked"] = str(outcome.pii_masked)
    if isinstance(outcome, Completed):
        headers["X-LLMOps-Cost-USD"] = f"{sum(e.cost_usd or 0.0 for e in recorder.events):.8f}"
        if outcome.output_action is not None:
            headers["X-LLMOps-Output-Guard"] = outcome.output_action.value
        if outcome.baseline_cost_usd is not None:
            headers["X-LLMOps-Baseline-Cost-USD"] = f"{outcome.baseline_cost_usd:.8f}"
    else:
        headers["X-LLMOps-Stream"] = "live"
    reason = _header_token(outcome.route.reason.split(":", 1)[0])
    if reason:
        headers["X-LLMOps-Route-Reason"] = reason
    p_easy = outcome.route.detail.get("p_easy")
    if isinstance(p_easy, int | float):
        headers["X-LLMOps-P-Easy"] = f"{p_easy:.4f}"
    return headers


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/v1/traces/{request_id}")
async def get_trace(
    request_id: str, request: Request, client: str = Depends(require_api_key)
) -> JSONResponse:
    """The stages of one of the caller's own requests. Another key's request looks unknown."""
    if request.app.state.settings.trace_api_enabled:
        events = await asyncio.to_thread(request.app.state.trace_store.get, request_id)
        if owned_by(events, client):
            return JSONResponse(
                {"request_id": request_id, "events": [public_event(e) for e in events]}
            )
    raise HTTPException(status_code=404, detail="Unknown request id")


@router.get("/v1/dashboard")
async def get_dashboard(
    request: Request,
    period: Period = "24h",
    utc_offset_minutes: int = Query(0, ge=-14 * 60, le=14 * 60),
    client: str = Depends(require_api_key),
) -> JSONResponse:
    """Totals and the latest requests of the caller's own key. Reading does not use the quota."""
    if not request.app.state.settings.trace_api_enabled:
        raise HTTPException(status_code=404, detail="The trace API is disabled")
    body = await asyncio.to_thread(
        load_dashboard, request.app.state.trace_store, client, period, utc_offset_minutes
    )
    # Unlike the rest, the budget is about the whole gateway, every key together.
    body["budget"] = await asyncio.to_thread(request.app.state.budget.report)
    return JSONResponse(body, headers={"Cache-Control": "no-store"})


async def _settle(request: Request, recorder: TraceRecorder) -> None:
    """Write the request's trace; if that fails, the budget still counts what it cost."""
    if not await flush_trace(request.app.state.trace_store, recorder):
        request.app.state.budget.add_unrecorded(recorder.events)


def _live_response(
    live: LiveStream, body: ChatCompletionRequest, request: Request, recorder: TraceRecorder
) -> StreamingResponse:
    """STREAM_MODE=live: the model's text goes out while it is being written.

    The status line and headers are final before the answer is, so a failure after the first
    byte can only be reported inside the stream, as an `error` event. The trace is written by a
    background task, which Starlette runs also when the client has gone away; the generator
    records what it can synchronously when it is cancelled.
    """
    response_id, created = f"chatcmpl-{request.state.request_id}", int(time.time())
    include_usage = body.stream_options is not None and body.stream_options.include_usage

    async def events():
        writer = SseWriter(response_id, created, live.model)
        yield writer.role()
        async for piece in live.pieces():
            yield writer.content(piece)
        if live.error:
            yield writer.error("The model's answer was cut off", "stream_interrupted")
        else:
            yield writer.finish(live.finish_reason)
            if include_usage:
                yield writer.usage(live.usage)
        yield writer.done()

    async def settle() -> None:
        await live.aclose()
        await _settle(request, recorder)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            **_route_headers(live, recorder),
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
        background=BackgroundTask(settle),
    )


@router.post("/v1/chat/completions")
async def chat_completions(
    body: ChatCompletionRequest, request: Request, client: str = Depends(require_budget)
) -> Response:
    """Errors (blocked input, no model available) are JSON whether or not a stream was asked."""
    request_id: str = request.state.request_id
    recorder = TraceRecorder(request_id)
    messages = [ChatMessage(m.role, m.content) for m in body.messages]
    live = body.stream and request.app.state.settings.stream_mode == "live"
    pipeline = request.app.state.pipeline
    started: LiveStream | None = None
    try:
        outcome = await (pipeline.run_stream if live else pipeline.run)(
            recorder,
            messages,
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            client_request_id=request.state.client_request_id,
            client=client,
        )
        if isinstance(outcome, LiveStream):
            started = outcome
    except ProviderUnavailableError:
        return JSONResponse(
            error_body("Upstream model unavailable", "upstream_error", "provider_unavailable"),
            status_code=502,
        )
    finally:
        if started is None:  # a live stream's trace is written when the stream ends
            await _settle(request, recorder)

    if isinstance(outcome, Blocked):
        # Only the category is returned; the exact rule that fired stays in the trace.
        category = outcome.guard.reason.split(":", 1)[0]
        return JSONResponse(
            error_body(
                f"Request blocked by input guard ({category})",
                "invalid_request_error",
                "input_blocked",
            ),
            status_code=400,
        )

    if isinstance(outcome, LiveStream):
        return _live_response(outcome, body, request, recorder)

    response = outcome.response
    response_id, created = f"chatcmpl-{request_id}", int(time.time())
    headers = _route_headers(outcome, recorder)
    usage = {
        "prompt_tokens": response.prompt_tokens,
        "completion_tokens": response.completion_tokens,
        "total_tokens": response.prompt_tokens + response.completion_tokens,
    }
    if body.stream:
        include_usage = body.stream_options is not None and body.stream_options.include_usage
        return StreamingResponse(
            sse_events(
                response_id=response_id,
                created=created,
                model=response.model,
                content=response.content,
                finish_reason=response.finish_reason,
                usage=usage if include_usage else None,
            ),
            media_type="text/event-stream",
            headers={**headers, "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )
    return JSONResponse(
        headers=headers,
        content={
            "id": response_id,
            "object": "chat.completion",
            "created": created,
            "model": response.model,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": response.content},
                    "finish_reason": response.finish_reason,
                }
            ],
            "usage": usage,
        },
    )
