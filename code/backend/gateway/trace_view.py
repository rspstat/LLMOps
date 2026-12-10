"""What a client may see of its own request's trace.

The trace holds more than the client should get back. Left out: the stored request text, upstream
error messages, and everything that would help someone tune an attack against the input guard
(which rule fired, the classifier's score and threshold).
"""

from collections.abc import Sequence
from typing import Any

from gateway.trace import TraceEvent, client_of

_DETAIL_FIELDS = frozenset(
    {
        "reason",
        "input_chars",
        "pii",
        "route",
        "provider",
        "fallback",
        "finish_reason",
        "streamed",
        "first_token_ms",
        "policy_version",
        "threshold",
        "p_easy",
        "probabilities",
        "rule_hint",
        "passages",
        # Also a response header, except on a live stream, whose headers are sent too early.
        "baseline_cost_usd",
    }
)


def public_event(event: TraceEvent) -> dict[str, Any]:
    detail = {k: v for k, v in event.detail.items() if k in _DETAIL_FIELDS}
    confidence = event.confidence
    if event.stage == "guard":
        # Only the category (`prompt_injection`, `pii`), as in the error response.
        if "reason" in detail:
            detail["reason"] = str(detail["reason"]).split(":", 1)[0]
        confidence = None
    if "error" in event.detail:
        detail["failed"] = True
    return {
        "seq": event.seq,
        "stage": event.stage,
        "decision": event.decision,
        "confidence": confidence,
        "model": event.model,
        "prompt_tokens": event.prompt_tokens,
        "completion_tokens": event.completion_tokens,
        "cost_usd": event.cost_usd,
        "latency_ms": event.latency_ms,
        "detail": detail,
        "created_at": event.created_at,
    }


def owned_by(events: Sequence[TraceEvent], client: str) -> bool:
    """The first event of every request records which key made it."""
    return bool(events) and client_of(events[0]) == client
