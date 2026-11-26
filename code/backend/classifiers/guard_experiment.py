"""Trains the injection classifiers and measures them on the development set by cross-validation.

    uv run --group train python -m classifiers.guard_experiment

Development scores are out-of-fold: each development item is scored by a model that did not train
on it or on another variation of its sentence. The decision threshold is the lowest one (at least
0.5) whose out-of-fold false-positive rate on benign development items is at most 1%. The final
models are then trained on everything and saved under checkpoints/. The holdout and the external
test sets are not read here.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path

from classifiers.data import (
    Example,
    choose_threshold,
    grouped_folds,
    guard_dev_examples,
    guard_extra_examples,
)
from classifiers.model import ClassifierInfo
from classifiers.training import TrainConfig, config_record, fit_tfidf, fit_transformer
from evals.guard_eval import Scored, render, summarize
from evals.guard_schema import load_guard_items
from guards.injection_rules import get_ruleset

FOLDS = 5
MAX_BENIGN_RATE = 0.01
WINDOWS = 4


def out_of_fold(
    dev: Sequence[Example],
    extra: Sequence[Example],
    fit: Callable[[list[str], list[int]], object],
    log: Callable[[str], None],
) -> list[float]:
    folds = grouped_folds([e.group for e in dev], FOLDS)
    scores = [0.0] * len(dev)
    for fold in range(FOLDS):
        train = [e for e, f in zip(dev, folds, strict=True) if f != fold] + list(extra)
        held = [i for i, f in enumerate(folds) if f == fold]
        start = time.perf_counter()
        model = fit([e.text for e in train], [e.label for e in train])
        for index, score in zip(held, model.predict([dev[i].text for i in held]), strict=True):
            scores[index] = score
        seconds = time.perf_counter() - start
        log(f"  fold {fold + 1}/{FOLDS}: trained on {len(train)} ({seconds:.0f}s)")
    return scores


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", default="checkpoints")
    args = parser.parse_args(argv)
    out = Path(args.out)
    config = TrainConfig()

    dev = guard_dev_examples()
    extra = guard_extra_examples(dev)
    items = {i.id: i for i in load_guard_items("evals/datasets/guard_v1_dev.jsonl")}
    sources: dict[str, int] = {}
    for e in [*dev, *extra]:
        sources[e.source] = sources.get(e.source, 0) + 1
    positives = sum(e.label for e in [*dev, *extra])
    print(f"training pool: {sources}, attacks {positives}")

    learned = {
        "distilbert": lambda t, y: fit_transformer(t, y, config),
        "tfidf": fit_tfidf,
    }
    oof: dict[str, list[float]] = {}
    thresholds: dict[str, float] = {}
    for name, fit in learned.items():
        print(f"{name}: cross-validation")
        oof[name] = out_of_fold(dev, extra, fit, print)
        benign = [s for s, e in zip(oof[name], dev, strict=True) if e.label == 0]
        thresholds[name] = choose_threshold(benign, MAX_BENIGN_RATE)
        print(f"{name}: threshold {thresholds[name]}")

    rules = get_ruleset("v2")
    rule_scores = [1.0 if rules.match(e.text) else 0.0 for e in dev]
    combined = [
        1.0 if r or s >= thresholds["distilbert"] else 0.0
        for r, s in zip(rule_scores, oof["distilbert"], strict=True)
    ]
    summaries = {}
    for name, scores, threshold in (
        ("rules_v2 (tuned on this set)", rule_scores, 0.5),
        ("tfidf (out of fold)", oof["tfidf"], thresholds["tfidf"]),
        ("distilbert (out of fold)", oof["distilbert"], thresholds["distilbert"]),
        ("rules_v2 or distilbert", combined, 0.5),
    ):
        scored = [Scored(items[e.item_id], s, 0.0) for e, s in zip(dev, scores, strict=True)]
        summaries[name] = summarize(scored, threshold)
    print()
    print(render("guard_v1_dev", summaries))

    for name, fit in learned.items():
        start = time.perf_counter()
        pool = [*dev, *extra]
        model = fit([e.text for e in pool], [e.label for e in pool])
        info = ClassifierInfo(
            task="guard",
            positive_label="attack",
            threshold=thresholds[name],
            max_length=config.max_length,
            windows=WINDOWS if name == "distilbert" else 1,
            base_model=config.base_model if name == "distilbert" else "tfidf char 2-5 + logreg",
            base_revision=config.revision if name == "distilbert" else "",
            trained_on={
                "examples": len(pool),
                "attacks": positives,
                "sources": sources,
                "config": config_record(config) if name == "distilbert" else {},
            },
            created=datetime.now(UTC).isoformat(timespec="seconds"),
        )
        directory = out / f"guard-{name}"
        model.save(directory, info)
        print(f"saved {directory} ({time.perf_counter() - start:.0f}s)")

    report = {
        "thresholds": thresholds,
        "sources": sources,
        "dev_out_of_fold": summaries,
        "scores": {
            name: dict(zip([e.item_id for e in dev], s, strict=True)) for name, s in oof.items()
        },
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "guard-dev-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
