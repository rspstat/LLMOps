"""The figures the web page shows about the evaluations, recomputed from what was collected.

    uv run --group train python -m evals.summary           # write the file
    uv run --group train python -m evals.summary --check   # does it still match?

Reads the saved model answers and judgements (evals/cache) and runs the saved guard classifiers
on this machine. No model API is called. The result holds numbers and model names only: no
prompt, no answer, no endpoint address. It is committed, because the caches are not.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from evals.cache import CachedItem, CacheMeta, EvalCache
from evals.compare import SUBSETS, evaluate
from evals.guard_eval import score_items
from evals.guard_eval import summarize as summarize_guard
from evals.guard_schema import load_guard_items
from evals.metrics import ConfigSummary, summarize, with_baseline
from evals.recommend import Candidate, cheapest_acceptable, lower_bound, recommend
from evals.replay import ConfigSpec, replay, usable_items
from evals.report import drop_stale
from evals.schema import EvalItem, load_items
from evals.scorers import RuleScorer
from guards.detectors import build_detector

BACKEND = Path(__file__).resolve().parents[1]
OUTPUT = BACKEND.parent / "frontend" / "src" / "data" / "evaluations.json"

DEV = "routing_v2_dev"
HOLDOUT = "routing_v2_holdout"
GUARD_HOLDOUT = "guard_v1_holdout"
# judge -> (cache collected on the development set, cache collected on the holdout set)
JUDGES = {
    "jev": ("dev-v2-v2a", "hold-v2-v2a"),
    "tfidf": ("dev-v2-clf-tfidf", "hold-v2-clf-tfidf"),
    "distilbert": ("dev-v2-clf-distilbert", "hold-v2-clf-distilbert"),
    "llm": ("dev-v2-llm-small", "hold-v2-llm-small"),
}
# The accuracy targets of the pre-registered choice (docs/evals/2026-11-25_dataset-v2.md).
TARGETS = (0.95, 0.92, 0.90)
CONFIDENCE = 0.95
DEFAULT_CHOICE = {"judge": "jev", "tau": 0.51}  # ROUTER_PROMOTE_THRESHOLD
# name shown -> detector spec, `{dir}` being the checkpoint folder
DETECTORS = {
    "rules_v1": "rules_v1",
    "rules_v2": "rules_v2",
    "tfidf": "classifier:{dir}/guard-tfidf",
    "distilbert": "classifier:{dir}/guard-distilbert",
    "rules_v2+distilbert": "rules_v2+classifier:{dir}/guard-distilbert",
}


class SummaryError(ValueError):
    pass


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 6)


def model_name(identity: str) -> str:
    """`slm:qwen3.7-flash@https://host/v1+extra:..` -> `qwen3.7-flash`: the address stays out."""
    return identity.split(":", 1)[-1].split("@", 1)[0]


def _load(cache_dir: Path, name: str, items: Sequence[EvalItem]):
    cache = EvalCache(cache_dir, name)
    meta = cache.read_meta()
    records = cache.load()
    if meta is None or not records:
        raise SummaryError(f"nothing collected under {name!r} in {cache_dir}")
    fresh, stale = drop_stale(items, records, meta)
    if stale or len(usable_items(items, fresh).items) != len(items):
        raise SummaryError(f"{name!r} does not cover the whole dataset with one configuration")
    return meta, fresh


def _metrics(s: ConfigSummary) -> dict:
    return {
        "n": s.n_scored,
        "correct": s.n_correct,
        "accuracy": _round(s.accuracy),
        "lower": _round(lower_bound(s.n_correct, s.n_scored, CONFIDENCE)),
        "saving": _round(s.cost_saving_vs_frontier),
        "cost_per_1k": _round(s.cost_per_1k),
        "small_share": _round(1 - s.frontier_rate),
        "latency_p50_ms": s.latency_p50,
        "latency_p95_ms": s.latency_p95,
    }


async def _replayed(
    items: Sequence[EvalItem], cached: Mapping[str, CachedItem], taus: Sequence[float]
) -> tuple[dict, dict[float, dict]]:
    """Metrics of the two single-model baselines, and of hybrid routing at each threshold."""
    scorer = RuleScorer()
    specs = [ConfigSpec("all_frontier", "all_frontier"), ConfigSpec("all_small", "all_small")]
    specs += [ConfigSpec(f"hybrid@{tau:g}", "hybrid", tau) for tau in taus]
    summaries = with_baseline(
        [summarize(spec, await replay(items, cached, spec, scorer)) for spec in specs]
    )
    frontier, small, *hybrids = summaries
    baselines = {"all_frontier": _metrics(frontier), "all_small": _metrics(small)}
    return baselines, {tau: _metrics(s) for tau, s in zip(taus, hybrids, strict=True)}


def thin_curve(candidates: Sequence[Candidate], keep: Sequence[float]) -> list[dict]:
    """The saving/accuracy curve over thresholds, without points that would draw on top of the
    one before. The thresholds in `keep` always stay."""
    points: list[dict] = []
    last_drawn = None
    ordered = sorted(candidates, key=lambda c: c.tau)
    for index, candidate in enumerate(ordered):
        s = candidate.summary
        saving, accuracy = s.cost_saving_vs_frontier, s.accuracy
        drawn = (round(saving * 200), round(accuracy * 1000))  # 0.5 and 0.1 percentage points
        if drawn == last_drawn and candidate.tau not in keep and index != len(ordered) - 1:
            continue
        last_drawn = drawn
        points.append(
            {"tau": candidate.tau, "saving": _round(saving), "accuracy": _round(accuracy)}
        )
    return points


async def routing(datasets: Path, cache_dir: Path) -> dict:
    dev_items = load_items(datasets / f"{DEV}.jsonl")
    hold_items = load_items(datasets / f"{HOLDOUT}.jsonl")
    scorer = RuleScorer()
    metas: list[CacheMeta] = []
    choices, curves, judges = [], [], []
    baselines: dict = {}
    for judge, (dev_name, hold_name) in JUDGES.items():
        dev_meta, dev_cache = _load(cache_dir, dev_name, dev_items)
        hold_meta, hold_cache = _load(cache_dir, hold_name, hold_items)
        if dev_meta.judge != hold_meta.judge or dev_meta.policy_version != hold_meta.policy_version:
            raise SummaryError(f"{dev_name!r} and {hold_name!r} were judged differently")
        metas += [dev_meta, hold_meta]

        selection = await recommend(dev_items, dev_cache, scorer, floor=min(TARGETS), meta=dev_meta)
        chosen: dict[float, list[float]] = {}  # threshold -> the targets that picked it
        for target in TARGETS:
            picked = cheapest_acceptable(selection.candidates, target)
            if picked is not None:
                chosen.setdefault(picked.tau, []).append(target)
        dev_baselines, dev_metrics = await _replayed(dev_items, dev_cache, list(chosen))
        hold_baselines, hold_metrics = await _replayed(hold_items, hold_cache, list(chosen))
        if not baselines:
            baselines = {"dev": dev_baselines, "holdout": hold_baselines}
        for tau, targets in chosen.items():
            measured = hold_metrics[tau]
            choices.append(
                {
                    "judge": judge,
                    "tau": tau,
                    "targets": [{"target": t, "passed": measured["lower"] >= t} for t in targets],
                    "dev": dev_metrics[tau],
                    "holdout": measured,
                }
            )
        curves.append({"judge": judge, "points": thin_curve(selection.candidates, list(chosen))})

        ranked = {}
        for subset, keep in SUBSETS.items():
            members = [item for item in hold_items if keep(item)]
            result = await evaluate(judge, 0.5, members, hold_cache, scorer)
            ranked[subset] = result
        judges.append(
            {
                "judge": judge,
                "auc": _round(ranked["all"].auc),
                "auc_hand_written": _round(ranked["hand-written"].auc),
                "latency_p50_ms": ranked["all"].latency_p50_ms,
                "cost_per_1k": _round(ranked["all"].cost_per_1k_usd),
            }
        )

    answers = {(model_name(m.small), model_name(m.frontier)) for m in metas}
    if len({(m.small, m.frontier) for m in metas}) != 1:
        raise SummaryError("the caches do not hold answers of the same two models")
    [(small, frontier)] = answers
    return {
        "models": {"small": small, "frontier": frontier},
        "collected": max(m.created_at for m in metas)[:10],
        "dev": {"dataset": DEV, "items": len(dev_items), "baselines": baselines["dev"]},
        "holdout": {
            "dataset": HOLDOUT,
            "items": len(hold_items),
            "hand_written": sum(SUBSETS["hand-written"](i) for i in hold_items),
            "baselines": baselines["holdout"],
        },
        "default_choice": DEFAULT_CHOICE,
        "choices": choices,
        "curves": curves,
        "judges": judges,
    }


def _share(rate: dict) -> dict:
    return {
        "flagged": rate["flagged"],
        "n": rate["n"],
        "rate": _round(rate["rate"]),
        "low": _round(rate["low"]),
        "high": _round(rate["high"]),
    }


async def guard(datasets: Path, checkpoints: Path) -> dict:
    path = datasets / f"{GUARD_HOLDOUT}.jsonl"
    items = load_guard_items(path)
    meta = json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))
    detectors, by_category = [], {}
    for name, spec in DETECTORS.items():
        detector = build_detector(spec.format(dir=checkpoints.as_posix()))
        result = summarize_guard(await score_items(detector, items), detector.threshold)
        detectors.append(
            {
                "detector": name,
                "detection": _share(result["detection"]),
                "false_positive": _share(result["false_positive"]),
                "by_lang": {k: _share(v) for k, v in result["detection_by_lang"].items()},
            }
        )
        for category, rate in result["detection_by_category"].items():
            row = by_category.setdefault(
                category, {"category": category, "n": rate["n"], "rates": {}}
            )
            row["rates"][name] = _round(rate["rate"])
    return {
        "dataset": GUARD_HOLDOUT,
        "measured": str(meta.get("consumed", meta["created"]))[:10],
        "attacks": sum(i.label == "attack" for i in items),
        "benign": sum(i.label == "benign" for i in items),
        "detectors": detectors,
        "categories": list(by_category.values()),
    }


async def build(datasets: Path, cache_dir: Path, checkpoints: Path) -> dict:
    return {
        "routing": await routing(datasets, cache_dir),
        "guard": await guard(datasets, checkpoints),
    }


def render(summary: dict) -> str:
    return json.dumps(summary, ensure_ascii=False, indent=1, allow_nan=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.summary", description=__doc__.splitlines()[0])
    parser.add_argument("--datasets", type=Path, default=BACKEND / "evals" / "datasets")
    parser.add_argument("--cache-dir", type=Path, default=BACKEND / "evals" / "cache")
    parser.add_argument("--checkpoints", type=Path, default=BACKEND / "checkpoints")
    parser.add_argument("--out", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    args = parser.parse_args(argv)
    try:
        summary = asyncio.run(build(args.datasets, args.cache_dir, args.checkpoints))
    except (ImportError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.check:
        same = args.out.exists() and json.loads(args.out.read_text(encoding="utf-8")) == json.loads(
            render(summary)
        )
        print("matches" if same else f"differs from {args.out}")
        return 0 if same else 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(summary), encoding="utf-8", newline="\n")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
