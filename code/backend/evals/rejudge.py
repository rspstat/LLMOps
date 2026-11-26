"""Runs a different judge over answers that were already collected.

The small and frontier answers are copied from a source cache, so comparing judges (Jev with
another policy, a local classifier, a chat model) costs only the judge calls.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from evals.cache import CachedItem, CacheMeta, EvalCache
from evals.collect import JudgeTarget, _judge, key_from_parts
from evals.schema import EvalItem
from providers.base import estimate_tokens
from router.policy import build_state


@dataclass(slots=True)
class RejudgeStats:
    total: int = 0
    reused: int = 0
    judged: int = 0
    spent_usd: float = 0.0
    stopped_by_budget: bool = False
    failed_items: list[str] = field(default_factory=list)
    missing: int = 0  # items the source cache does not have


def _key(item: EvalItem, source: CacheMeta, judge: JudgeTarget) -> str:
    return key_from_parts(
        item, source.small, source.frontier, judge.identity, judge.policy.version, source.max_tokens
    )


def pending(
    items: Sequence[EvalItem],
    records: Mapping[str, CachedItem],
    done: Mapping[str, CachedItem],
    source: CacheMeta,
    judge: JudgeTarget,
) -> list[EvalItem]:
    """Items that have source answers and no judgement under the current judge yet."""
    return [
        item
        for item in items
        if item.id in records
        and (item.id not in done or done[item.id].key != _key(item, source, judge))
    ]


def estimate_cost(items: Sequence[EvalItem], judge: JudgeTarget, output_tokens: int) -> float:
    """Upper bound assuming every reply uses `output_tokens` (~4 characters per token)."""
    return sum(
        judge.price.cost(estimate_tokens(build_state(item.prompt, judge.policy)), output_tokens)
        for item in items
    )


def target_meta(name: str, created_at: str, source: CacheMeta, judge: JudgeTarget) -> CacheMeta:
    prices = {k: v for k, v in source.prices.items() if k != "judge"}
    prices["judge"] = {"input": judge.price.input_per_mtok, "output": judge.price.output_per_mtok}
    return source.model_copy(
        update={
            "name": name,
            "created_at": created_at,
            "judge": judge.identity,
            "policy_version": judge.policy.version,
            "prices": prices,
        }
    )


async def rejudge(
    items: Sequence[EvalItem],
    records: Mapping[str, CachedItem],
    source: CacheMeta,
    target: EvalCache,
    judge: JudgeTarget,
    *,
    budget_usd: float | None = None,
    progress: Callable[[str], None] | None = None,
) -> RejudgeStats:
    """Judge each item once and write source answers plus the new judgement to `target`."""
    stats = RejudgeStats(total=len(items))
    done = target.load()
    for index, item in enumerate(items, start=1):
        record = records.get(item.id)
        if record is None:
            stats.missing += 1
            continue
        key = _key(item, source, judge)
        if item.id in done and done[item.id].key == key:
            stats.reused += 1
            continue
        if budget_usd is not None and stats.spent_usd >= budget_usd:
            stats.stopped_by_budget = True
            break
        judgement = await _judge(judge, item)
        target.append(
            CachedItem(
                item_id=item.id,
                key=key,
                small=record.small,
                frontier=record.frontier,
                judge=judgement,
            )
        )
        stats.judged += 1
        stats.spent_usd += judgement.cost_usd
        if judgement.error:
            stats.failed_items.append(item.id)
        if progress:
            progress(f"[{index}/{len(items)}] {item.id} (spent ${stats.spent_usd:.6f})")
    return stats
