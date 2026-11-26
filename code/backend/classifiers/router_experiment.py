"""Trains "can the small model answer this?" classifiers and writes them into evaluation caches.

    uv run --group train python -m classifiers.router_experiment

The caches reuse the recorded small and frontier answers and swap only the judgement, so
`evals.run report` and `evals.run recommend` compare a classifier with Jev at no cost:

- dev-v2-clf-<variant>: routing_v2_dev with out-of-fold judgements (choose the threshold here)
- hold-v2-clf-<variant>: routing_v2_holdout judged by a model trained on the whole pool

Variants: `distilbert` (measured labels), `tfidf` (measured labels), `author` (DistilBERT on the
dataset author's easy/hard labels). Items made from one template stay in one fold.
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from classifiers.data import Example, grouped_folds, router_examples
from classifiers.model import ClassifierInfo
from classifiers.training import TrainConfig, config_record, fit_tfidf, fit_transformer
from evals.cache import CachedItem, CacheMeta, EvalCache, JudgeCall
from evals.collect import key_from_parts
from evals.schema import EvalItem, file_hash, load_items

FOLDS = 5
CACHE_DIR = Path("evals/cache")
DEV = Path("evals/datasets/routing_v2_dev.jsonl")
HOLDOUT = Path("evals/datasets/routing_v2_holdout.jsonl")
POLICY = "classifier"  # a classifier reads no policy text; the name keeps caches apart


def judgement(p_easy: float, model: str, latency_ms: int) -> JudgeCall:
    p = round(min(max(p_easy, 0.0), 1.0), 6)
    probabilities = {"easy": p, "hard": round(1 - p, 6)}
    return JudgeCall(
        choice="easy" if p >= 0.5 else "hard",
        probabilities=probabilities,
        confidence=max(probabilities.values()),
        model=model,
        latency_ms=latency_ms,
    )


def timed_predictions(model, items: Sequence[EvalItem]) -> list[tuple[float, int]]:
    """One item at a time, as the gateway would call it."""
    results = []
    for item in items:
        start = time.perf_counter()
        score = model.predict([item.prompt], windows=1)[0]
        results.append((score, round((time.perf_counter() - start) * 1000)))
    return results


def write_cache(
    name: str,
    dataset: Path,
    source: str,
    judge: str,
    judged: dict[str, JudgeCall],
    cache_dir: Path = CACHE_DIR,
) -> int:
    """A copy of the `source` cache with the judge replaced by `judged`."""
    original = EvalCache(cache_dir, source)
    meta, records = original.read_meta(), original.load()
    if meta is None:
        raise FileNotFoundError(f"no source cache {source!r}")
    target = EvalCache(cache_dir, name)
    target.jsonl_path.unlink(missing_ok=True)
    written = 0
    for item in load_items(dataset):
        record = records.get(item.id)
        if record is None or item.id not in judged:
            continue
        key = key_from_parts(item, meta.small, meta.frontier, judge, POLICY, meta.max_tokens)
        target.append(
            CachedItem(
                item_id=item.id,
                key=key,
                small=record.small,
                frontier=record.frontier,
                judge=judged[item.id],
            )
        )
        written += 1
    target.write_meta(
        CacheMeta(
            name=name,
            created_at=datetime.now(UTC).isoformat(),
            dataset=file_hash(dataset),
            small=meta.small,
            frontier=meta.frontier,
            judge=judge,
            policy_version=POLICY,
            max_tokens=meta.max_tokens,
            prices={**meta.prices, "judge": {"input": 0.0, "output": 0.0}},
        )
    )
    return written


def out_of_fold(
    pool: Sequence[Example], fit: Callable, items: dict[str, EvalItem], log: Callable[[str], None]
) -> dict[str, tuple[float, int]]:
    """Judgements for the pool items present in `items`, each from a model that never saw it."""
    folds = grouped_folds([e.group for e in pool], FOLDS)
    results: dict[str, tuple[float, int]] = {}
    for fold in range(FOLDS):
        train = [e for e, f in zip(pool, folds, strict=True) if f != fold]
        held = [
            items[e.item_id]
            for e, f in zip(pool, folds, strict=True)
            if f == fold and e.item_id in items
        ]
        model = fit([e.text for e in train], [e.label for e in train])
        for item, result in zip(held, timed_predictions(model, held), strict=True):
            results[item.id] = result
        log(f"  fold {fold + 1}/{FOLDS}: trained on {len(train)}, judged {len(held)}")
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="checkpoints")
    args = parser.parse_args(argv)
    out = Path(args.out)
    config = TrainConfig()

    dev = {i.id: i for i in load_items(DEV)}
    holdout = load_items(HOLDOUT)
    measured = router_examples(label="measured")
    author = router_examples(label="author")
    variants = {
        "distilbert": (measured, lambda t, y: fit_transformer(t, y, config)),
        "tfidf": (measured, fit_tfidf),
        "author": (author, lambda t, y: fit_transformer(t, y, config)),
    }
    for variant, (pool, fit) in variants.items():
        positives = sum(e.label for e in pool)
        print(f"{variant}: {len(pool)} examples, {positives} positive; cross-validation")
        judge = f"classifier:{variant}"
        results = out_of_fold(pool, fit, dev, print)
        judged = {k: judgement(p, judge, ms) for k, (p, ms) in results.items()}
        count = write_cache(f"dev-v2-clf-{variant}", DEV, "dev-v2-v2a", judge, judged)
        print(f"{variant}: wrote dev-v2-clf-{variant} ({count} items)")

        model = fit([e.text for e in pool], [e.label for e in pool])
        final = timed_predictions(model, holdout)
        judged = {i.id: judgement(p, judge, ms) for i, (p, ms) in zip(holdout, final, strict=True)}
        count = write_cache(f"hold-v2-clf-{variant}", HOLDOUT, "hold-v2-v2a", judge, judged)
        print(f"{variant}: wrote hold-v2-clf-{variant} ({count} items)")

        is_transformer = variant != "tfidf"
        info = ClassifierInfo(
            task="router",
            positive_label="easy",
            threshold=0.5,  # the router's own ROUTER_PROMOTE_THRESHOLD applies
            max_length=config.max_length,
            windows=1,
            base_model=config.base_model if is_transformer else "tfidf char 2-5 + logreg",
            base_revision=config.revision if is_transformer else "",
            trained_on={
                "examples": len(pool),
                "positive": positives,
                "labels": "author" if variant == "author" else "measured small-model correctness",
                "config": config_record(config) if is_transformer else {},
            },
            created=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        model.save(out / f"router-{variant}", info)
        print(f"{variant}: saved {out / f'router-{variant}'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
