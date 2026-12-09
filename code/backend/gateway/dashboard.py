"""Totals over one client's past requests, computed from their traces (GET /v1/dashboard).

Only figures leave this module: no request or answer text, no input hash, no upstream error
message, and of a blocked request only the category, as in the error response.
"""

import math
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Literal

from gateway.trace import RequestWindow, TraceEvent, TraceStore, utc_iso

Period = Literal["24h", "7d", "30d"]

# name -> (number of buckets, width of one). The last bucket is the one `now` falls in.
PERIODS: dict[str, tuple[int, timedelta]] = {
    "24h": (24, timedelta(hours=1)),
    "7d": (7, timedelta(days=1)),
    "30d": (30, timedelta(days=1)),
}
# Requests read for one answer. Beyond it the totals cover the newest ones and say so.
MAX_REQUESTS = 5000
RECENT_REQUESTS = 50


def bucket_starts(period: str, now: datetime, utc_offset_minutes: int) -> list[datetime]:
    """Oldest first. Hours and days begin where they do on the viewer's clock."""
    count, width = PERIODS[period]
    local = now.astimezone(timezone(timedelta(minutes=utc_offset_minutes)))
    last = local.replace(minute=0, second=0, microsecond=0)
    if width >= timedelta(days=1):
        last = last.replace(hour=0)
    return [last - width * back for back in reversed(range(count))]


def _output_verdict(output: TraceEvent | None, safety: TraceEvent | None) -> str | None:
    """What happened to the answer. A withheld answer is `block` whichever check withheld it."""
    if safety is not None and safety.decision == "harmful":
        return "block"
    return output.decision if output else None


def summarize_request(events: Sequence[TraceEvent]) -> dict[str, Any]:
    """One request as a row. `events` are the stages of that request, ordered by `seq`."""
    stage: dict[str, TraceEvent] = {}
    for event in events:
        stage.setdefault(event.stage, event)
    guard, router, output = stage.get("guard"), stage.get("router"), stage.get("output_guard")
    safety = stage.get("output_safety")
    answer = next((e for e in events if e.stage == "provider" and e.decision == "ok"), None)

    blocked = guard is not None and guard.decision == "block"
    status = "blocked" if blocked else "answered" if answer else "failed"
    p_easy = router.detail.get("p_easy") if router else None
    return {
        "request_id": events[0].request_id,
        "created_at": events[0].created_at,
        "status": status,
        "block_reason": str(guard.detail.get("reason", "")).split(":", 1)[0] if blocked else None,
        "route": router.decision if router else None,
        "p_easy": p_easy if isinstance(p_easy, int | float) else None,
        "model": answer.model if answer else None,
        "fallback": bool(answer and answer.detail.get("fallback")),
        "pii_masked": guard is not None and guard.decision == "mask",
        "output_guard": _output_verdict(output, safety),
        "prompt_tokens": (answer.prompt_tokens or 0) if answer else 0,
        "completion_tokens": (answer.completion_tokens or 0) if answer else 0,
        # Everything the request spent: the judge and every attempt, as in X-LLMOps-Cost-USD.
        "cost_usd": sum(e.cost_usd or 0.0 for e in events),
        # None when no frontier price was set, or the request predates the recording of it.
        "baseline_usd": answer.detail.get("baseline_cost_usd") if answer else None,
        # The judge's time is already inside the router's.
        "latency_ms": sum(e.latency_ms or 0 for e in events if e.stage != "judge"),
    }


def percentile(values: Sequence[int], quantile: float) -> int | None:
    """Nearest rank: always one of the observed values."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(math.ceil(quantile * len(ordered)) - 1, 0)]


def _money(rows: Sequence[dict]) -> dict[str, float]:
    """Savings compare like with like: only requests that have a baseline enter both sides."""
    compared = [r for r in rows if r["baseline_usd"] is not None]
    return {
        "cost_usd": sum(r["cost_usd"] for r in rows),
        "compared_cost_usd": sum(r["cost_usd"] for r in compared),
        "baseline_usd": sum(r["baseline_usd"] for r in compared),
    }


def _counts(rows: Sequence[dict]) -> dict[str, int]:
    """`small` and `frontier` are the router's choice for answered requests."""
    answered = Counter(r["route"] for r in rows if r["status"] == "answered")
    status = Counter(r["status"] for r in rows)
    return {
        "small": answered["small"],
        "frontier": answered["frontier"],
        "blocked": status["blocked"],
        "failed": status["failed"],
    }


def _totals(rows: Sequence[dict]) -> dict[str, Any]:
    answered = [r for r in rows if r["status"] == "answered"]
    latencies = [r["latency_ms"] for r in answered]
    money = _money(rows)
    saved = money["baseline_usd"] - money["compared_cost_usd"]
    return {
        "requests": len(rows),
        "answered": len(answered),
        **_counts(rows),
        "blocked_by": dict(Counter(r["block_reason"] for r in rows if r["status"] == "blocked")),
        "fallbacks": sum(r["fallback"] for r in answered),
        "pii_masked": sum(r["pii_masked"] for r in rows),
        "output_flagged": sum(r["output_guard"] in ("mask", "block") for r in answered),
        "prompt_tokens": sum(r["prompt_tokens"] for r in answered),
        "completion_tokens": sum(r["completion_tokens"] for r in answered),
        **money,
        "compared": sum(r["baseline_usd"] is not None for r in rows),
        "saved_usd": saved,
        "saved_rate": saved / money["baseline_usd"] if money["baseline_usd"] > 0 else None,
        "latency_p50_ms": percentile(latencies, 0.5),
        "latency_p95_ms": percentile(latencies, 0.95),
    }


def summarize(
    window: RequestWindow, period: str, now: datetime, utc_offset_minutes: int
) -> dict[str, Any]:
    starts = bucket_starts(period, now, utc_offset_minutes)
    width = PERIODS[period][1]
    rows = [summarize_request(events) for events in window.requests]

    in_bucket: list[list[dict]] = [[] for _ in starts]
    for row in rows:
        index = (datetime.fromisoformat(row["created_at"]) - starts[0]) // width
        # A request recorded while this answer was being built belongs to the current bucket.
        in_bucket[min(max(index, 0), len(starts) - 1)].append(row)

    return {
        "period": period,
        "since": utc_iso(starts[0]),
        "bucket_seconds": int(width.total_seconds()),
        "truncated": window.truncated,
        "totals": _totals(rows),
        "buckets": [
            {"start": start.isoformat(), **_counts(members), **_money(members)}
            for start, members in zip(starts, in_bucket, strict=True)
        ],
        "recent": rows[:RECENT_REQUESTS],
    }


def load_dashboard(
    store: TraceStore,
    client: str,
    period: str,
    utc_offset_minutes: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Blocking: call it off the event loop."""
    now = now or datetime.now(UTC)
    since = utc_iso(bucket_starts(period, now, utc_offset_minutes)[0])
    window = store.requests_since(client, since, MAX_REQUESTS)
    return summarize(window, period, now, utc_offset_minutes)
