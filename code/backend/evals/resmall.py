"""Runs a different small model over a dataset and keeps everything else from a source cache.

The frontier answers and the judge's decisions are copied, so the result is a complete cache that
`report`, `recommend` and `compare` can replay. Only the small model is called, so comparing it
with another small model (a hosted one against a self-served one) costs nothing when the server
is on this machine.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlparse

from evals.cache import CachedItem, CacheMeta, EvalCache
from evals.collect import ModelTarget, _complete, key_from_parts
from evals.schema import EvalItem

LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(slots=True)
class ResmallStats:
    total: int = 0
    reused: int = 0
    collected: int = 0
    missing: int = 0  # items the source cache does not have
    failed_items: list[str] = field(default_factory=list)
    empty_answers: list[str] = field(default_factory=list)


def is_loopback(base_url: str) -> bool:
    """Whether `base_url` points at this machine (a self-served model, not a billed API)."""
    return (urlparse(base_url).hostname or "") in LOOPBACK_HOSTS


def _key(item: EvalItem, source: CacheMeta, small_identity: str) -> str:
    return key_from_parts(
        item,
        small_identity,
        source.frontier,
        source.judge,
        source.policy_version,
        source.max_tokens,
    )


def target_meta(name: str, created_at: str, source: CacheMeta, small: ModelTarget) -> CacheMeta:
    prices = dict(source.prices)
    prices["small"] = {"input": small.price.input_per_mtok, "output": small.price.output_per_mtok}
    return source.model_copy(
        update={"name": name, "created_at": created_at, "small": small.identity, "prices": prices}
    )


def pending(
    items: Sequence[EvalItem],
    records: Mapping[str, CachedItem],
    done: Mapping[str, CachedItem],
    source: CacheMeta,
    small: ModelTarget,
) -> list[EvalItem]:
    """Items the source has answers for that this small model has not answered yet."""
    return [
        item
        for item in items
        if item.id in records
        and (item.id not in done or done[item.id].key != _key(item, source, small.identity))
    ]


async def resmall(
    items: Sequence[EvalItem],
    records: Mapping[str, CachedItem],
    source: CacheMeta,
    target: EvalCache,
    small: ModelTarget,
    *,
    progress: Callable[[str], None] | None = None,
) -> ResmallStats:
    """Ask `small` each item once (one after another: latency is measured) and write to `target`."""
    stats = ResmallStats(total=len(items))
    done = target.load()
    for index, item in enumerate(items, start=1):
        record = records.get(item.id)
        if record is None:
            stats.missing += 1
            continue
        key = _key(item, source, small.identity)
        if item.id in done and done[item.id].key == key:
            stats.reused += 1
            continue
        answer = await _complete(small, item, source.max_tokens)
        target.append(
            CachedItem(
                item_id=item.id,
                key=key,
                small=answer,
                frontier=record.frontier,
                judge=record.judge,
            )
        )
        stats.collected += 1
        if answer.error:
            stats.failed_items.append(item.id)
        if answer.empty:
            stats.empty_answers.append(item.id)
        if progress:
            progress(f"[{index}/{len(items)}] {item.id} ({answer.latency_ms} ms)")
    return stats
