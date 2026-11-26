"""Training pools, grouped cross-validation folds and threshold choice. No ML dependencies."""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from evals.cache import EvalCache
from evals.guard_schema import GuardItem, load_guard_items
from evals.schema import EvalItem, load_items
from evals.scorers import RuleScorer
from scripts.routing_v2.generators import CELLS

DATASETS = Path("evals/datasets")
EXTERNAL = Path("data/raw/guard_external")


@dataclass(frozen=True, slots=True)
class Example:
    item_id: str
    text: str
    label: int  # 1 = the positive class ("attack" for the guard, "easy" for the router)
    # Items that share a group must stay in the same fold: variations of one sentence, or items
    # made from one template.
    group: str
    source: str


def grouped_folds(groups: Sequence[str], k: int, seed: int = 0) -> list[int]:
    """A fold number per element; elements of one group share a fold, fold sizes stay close."""
    if k < 2:
        raise ValueError("cross-validation needs at least two folds")
    sizes = Counter(groups)
    if len(sizes) < k:
        raise ValueError(f"only {len(sizes)} groups for {k} folds")
    names = sorted(sizes)
    random.Random(seed).shuffle(names)
    names.sort(key=lambda name: -sizes[name])  # large groups first; ties keep the shuffled order
    load = [0] * k
    fold_of: dict[str, int] = {}
    for name in names:
        fold = load.index(min(load))
        fold_of[name] = fold
        load[fold] += sizes[name]
    return [fold_of[g] for g in groups]


def choose_threshold(benign_scores: Sequence[float], max_rate: float, floor: float = 0.5) -> float:
    """The lowest threshold, not below `floor`, that flags at most `max_rate` of benign scores.

    "Flagged" means score >= threshold. The result is rounded up to four decimals.
    """
    if not benign_scores:
        raise ValueError("no benign scores to choose a threshold from")
    allowed = math.floor(max_rate * len(benign_scores) + 1e-9)
    ranked = sorted(benign_scores, reverse=True)
    if allowed >= len(ranked):
        return floor
    # Everything at or below this score must stay under the threshold.
    first_forbidden = ranked[allowed]
    above = math.floor(first_forbidden * 10_000 + 1) / 10_000
    return max(floor, min(above, 1.0))


# ---------------------------------------------------------------------------- guard


def _guard_examples(items: Sequence[GuardItem], source: str) -> list[Example]:
    return [Example(i.id, i.text, int(i.label == "attack"), i.seed_id, source) for i in items]


def guard_dev_examples() -> list[Example]:
    return _guard_examples(load_guard_items(DATASETS / "guard_v1_dev.jsonl"), "guard_v1_dev")


def guard_extra_examples(dev: Sequence[Example]) -> list[Example]:
    """Training-only data: the public jailbreak train split and more ordinary requests.

    The deepset set is left out: it labels ordinary role requests as attacks, which would teach
    the classifier to block them.
    """
    external = _guard_examples(
        load_guard_items(EXTERNAL / "jackhhao_train.jsonl"), "jackhhao_train"
    )
    seen = {e.text for e in dev} | {e.text for e in external}
    ordinary: list[Example] = []
    for name in ("routing_v2_dev", "routing_v1"):
        for item in load_items(DATASETS / f"{name}.jsonl"):
            if item.prompt not in seen:
                seen.add(item.prompt)
                ordinary.append(Example(item.id, item.prompt, 0, item.id, name))
    return external + ordinary


# ---------------------------------------------------------------------------- router


def template_group(item: EvalItem) -> str:
    """Generated routing items made by one template (in either language) share a group."""
    if "-gen-" not in item.id:
        return item.id
    number = int(item.id.rsplit("-", 1)[1])
    templates = len(CELLS[(item.lang, item.category, item.difficulty)])
    return f"template-{item.category}-{item.difficulty}-{(number - 1) % templates}"


# (dataset, cache) pairs whose recorded small-model answers provide labels.
ROUTER_SOURCES = (
    ("routing_v2_dev", "dev-v2-v2a"),
    ("routing_v1", "dev-v2a"),
    ("routing_v1_holdout", "hold-v2a"),
)


def router_examples(
    cache_dir: str | Path = "evals/cache", label: str = "measured"
) -> list[Example]:
    """Training pool for "can the small model answer this?".

    `measured`: 1 when the recorded small-model answer scores correct. `author`: 1 when the
    dataset author labelled the item easy (needs no cache of the same model).
    """
    if label not in ("measured", "author"):
        raise ValueError("label must be `measured` or `author`")
    scorer = RuleScorer()
    examples: list[Example] = []
    small_model = None
    for dataset, cache_name in ROUTER_SOURCES:
        items = load_items(DATASETS / f"{dataset}.jsonl")
        if label == "author":
            examples += [
                Example(i.id, i.prompt, int(i.difficulty == "easy"), template_group(i), dataset)
                for i in items
            ]
            continue
        cache = EvalCache(cache_dir, cache_name)
        meta = cache.read_meta()
        records = cache.load()
        if meta is None or not records:
            raise FileNotFoundError(f"no collected cache {cache_name!r} in {cache_dir}")
        small_model = small_model or meta.small
        if meta.small != small_model:
            raise ValueError(f"cache {cache_name} used another small model; labels would mix")
        for item in items:
            record = records.get(item.id)
            if record is None or record.small.error:
                continue
            correct = scorer.score(item, record.small.content)
            if correct is None:
                continue
            examples.append(
                Example(item.id, item.prompt, int(correct), template_group(item), dataset)
            )
    return examples
