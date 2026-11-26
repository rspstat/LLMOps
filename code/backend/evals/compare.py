"""Compares judges on the same recorded model answers: accuracy, savings, ranking quality, speed.

    uv run python -m evals.compare --dataset evals/datasets/routing_v2_holdout.jsonl \\
        --judge jev=hold-v2-v2a@0.51 --judge clf=hold-v2-clf-distilbert@0.9

Each judge is `name=cache@threshold`. Only the cache is read; no model is called.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

from evals.cache import CachedItem, EvalCache
from evals.metrics import percentile, wilson_interval
from evals.recommend import z_one_sided
from evals.replay import ConfigSpec, replay, usable_items
from evals.schema import EvalItem, load_items
from evals.scorers import RuleScorer, Scorer


def ranking_auc(pairs: Sequence[tuple[float, bool]]) -> float | None:
    """Chance that a correct item gets a higher score than a wrong one (ties count half).

    None when there is no correct or no wrong item.
    """
    ordered = sorted(pairs, key=lambda p: p[0])
    positives = sum(ok for _, ok in ordered)
    negatives = len(ordered) - positives
    if not positives or not negatives:
        return None
    rank_sum, index = 0.0, 0
    while index < len(ordered):
        end = index
        while end + 1 < len(ordered) and ordered[end + 1][0] == ordered[index][0]:
            end += 1
        mean_rank = (index + end) / 2 + 1  # tied scores share the average rank
        rank_sum += mean_rank * sum(ok for _, ok in ordered[index : end + 1])
        index = end + 1
    return (rank_sum - positives * (positives + 1) / 2) / (positives * negatives)


@dataclass(frozen=True, slots=True)
class JudgeResult:
    name: str
    tau: float
    n: int
    accuracy: float
    lower: float  # one-sided 95% Wilson lower bound
    saving: float  # against sending everything to the frontier model
    small_share: float
    auc: float | None
    judge_errors: int
    latency_p50_ms: float
    cost_per_1k_usd: float  # judge calls only


async def evaluate(
    name: str,
    tau: float,
    items: Sequence[EvalItem],
    cached: Mapping[str, CachedItem],
    scorer: Scorer,
) -> JudgeResult:
    usable = usable_items(items, cached).items
    if not usable:
        raise ValueError(f"{name}: no usable items")
    routed = await replay(usable, cached, ConfigSpec(name, "hybrid", tau), scorer)
    baseline = await replay(usable, cached, ConfigSpec("all", "all_frontier"), scorer)
    correct = sum(o.correct is True for o in routed)
    n = len(routed)
    base_cost = sum(o.cost_usd for o in baseline)
    records = [cached[i.id] for i in usable]
    pairs = [
        (r.judge.probabilities.get("easy", 0.0), scorer.score(item, r.small.content) is True)
        for item, r in zip(usable, records, strict=True)
        if r.judge.error is None
    ]
    return JudgeResult(
        name=name,
        tau=tau,
        n=n,
        accuracy=correct / n,
        lower=wilson_interval(correct, n, z_one_sided(0.95))[0],
        saving=1 - sum(o.cost_usd for o in routed) / base_cost if base_cost else 0.0,
        small_share=sum(o.route == "small" for o in routed) / n,
        auc=ranking_auc(pairs),
        judge_errors=sum(r.judge.error is not None for r in records),
        latency_p50_ms=percentile([r.judge.latency_ms for r in records], 50),
        cost_per_1k_usd=1000 * sum(r.judge.cost_usd for r in records) / n,
    )


def render(title: str, results: Sequence[JudgeResult]) -> str:
    lines = [
        f"### {title}",
        "",
        "| 판정기 | τ | n | 정확도 (하한) | 상용 단독 대비 절감 | 소형 비율 | AUC | 판정 p50 | 판정 비용/1k |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        auc = "-" if r.auc is None else f"{r.auc:.3f}"
        lines.append(
            f"| {r.name} | {r.tau:g} | {r.n} | {r.accuracy:.1%} ({r.lower:.1%}) | {r.saving:.1%} "
            f"| {r.small_share:.0%} | {auc} | {r.latency_p50_ms:.0f} ms "
            f"| ${r.cost_per_1k_usd:.4f} |"
        )
    return "\n".join(lines) + "\n"


def parse_judge(spec: str) -> tuple[str, str, float]:
    name, _, rest = spec.partition("=")
    cache, _, tau = rest.partition("@")
    if not name or not cache or not tau:
        raise ValueError(f"--judge must look like name=cache@threshold, not {spec!r}")
    return name, cache, float(tau)


# Hand-written items of the v2 sets carry `-man-` in their id; generated ones share templates
# between the development and holdout files.
SUBSETS = {"all": lambda i: True, "hand-written": lambda i: "-man-" in i.id}


async def run(args: argparse.Namespace) -> int:
    items = load_items(args.dataset)
    scorer = RuleScorer()
    judges = [parse_judge(spec) for spec in args.judge]
    output: dict[str, list[dict]] = {}
    for subset, keep in SUBSETS.items():
        chosen = [i for i in items if keep(i)]
        if not chosen or (subset != "all" and len(chosen) == len(items)):
            continue
        results = []
        for name, cache_name, tau in judges:
            cached = EvalCache(args.cache_dir, cache_name).load()
            if not cached:
                raise ValueError(f"no collected data for {cache_name!r} in {args.cache_dir}")
            results.append(await evaluate(name, tau, chosen, cached, scorer))
        output[subset] = [asdict(r) for r in results]
        if not args.json:
            print(render(f"{subset} ({len(chosen)} items)", results))
    if args.json:
        print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.compare", description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", required=True)
    parser.add_argument("--judge", action="append", required=True, help="name=cache@threshold")
    parser.add_argument("--cache-dir", default="evals/cache")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
