from collections import Counter

import pytest

from classifiers.data import (
    choose_threshold,
    grouped_folds,
    guard_dev_examples,
    router_examples,
    template_group,
)
from evals.cache import CachedItem, CacheMeta, CallRecord, EvalCache, JudgeCall
from evals.schema import load_items

DEV = load_items("evals/datasets/routing_v2_dev.jsonl")


def test_grouped_folds_keep_groups_together_and_balance_sizes():
    groups = [f"g{i // 3}" for i in range(60)] + ["big"] * 10
    folds = grouped_folds(groups, 5, seed=3)
    assert len(folds) == 70 and set(folds) == set(range(5))
    by_group = {g: {f for gg, f in zip(groups, folds, strict=True) if gg == g} for g in groups}
    assert all(len(f) == 1 for f in by_group.values())
    sizes = Counter(folds)
    assert max(sizes.values()) - min(sizes.values()) <= 3
    assert grouped_folds(groups, 5, seed=3) == folds  # deterministic


def test_grouped_folds_reject_impossible_splits():
    with pytest.raises(ValueError, match="at least two folds"):
        grouped_folds(["a", "b"], 1)
    with pytest.raises(ValueError, match="only 2 groups"):
        grouped_folds(["a", "a", "b"], 3)


@pytest.mark.parametrize(
    ("scores", "rate", "expected"),
    [
        ([0.1] * 99 + [0.9], 0.01, 0.5),  # one flagged out of 100 is allowed
        ([0.1] * 98 + [0.8, 0.9], 0.01, 0.8001),  # the second must stay under
        ([0.2, 0.7, 0.95], 0.0, 0.9501),
        ([0.2, 0.3], 0.0, 0.5),  # never below the floor
        ([0.4, 0.6], 1.0, 0.5),
        ([1.0, 1.0], 0.0, 1.0),
    ],
)
def test_threshold_is_the_lowest_that_keeps_the_false_positive_rate(scores, rate, expected):
    threshold = choose_threshold(scores, rate)
    assert threshold == pytest.approx(expected)
    if threshold < 1.0:
        assert sum(s >= threshold for s in scores) <= rate * len(scores) + 1e-9


def test_threshold_needs_benign_scores():
    with pytest.raises(ValueError):
        choose_threshold([], 0.01)


def test_guard_examples_group_variations_of_one_sentence():
    examples = guard_dev_examples()
    assert {e.label for e in examples} == {0, 1}
    groups = Counter(e.group for e in examples if "ordinary" not in e.item_id)
    assert set(groups.values()) == {3}


def test_generated_routing_items_of_one_template_share_a_group():
    generated = [i for i in DEV if "-gen-" in i.id and i.category == "math"]
    groups = Counter(template_group(i) for i in generated)
    assert any(count > 1 for count in groups.values())
    first_en = next(i for i in generated if i.id == "v2d-en-math-easy-gen-01")
    first_ko = next(i for i in generated if i.id == "v2d-ko-math-easy-gen-01")
    assert template_group(first_en) == template_group(first_ko)  # same template, either language
    hand = next(i for i in DEV if "-man-" in i.id)
    assert template_group(hand) == hand.id


def write_cache(directory, name, items, small_model="slm:m", wrong=()):
    cache = EvalCache(directory, name)
    for item in items:
        answer = "nonsense" if item.id in wrong else item.reference[0]
        cache.append(
            CachedItem(
                item_id=item.id,
                key="k",
                small=CallRecord(content=answer),
                frontier=CallRecord(content=answer),
                judge=JudgeCall(choice="easy", probabilities={"easy": 1.0, "hard": 0.0}),
            )
        )
    cache.write_meta(
        CacheMeta(
            name=name,
            created_at="2026-01-01",
            dataset="x",
            small=small_model,
            frontier="f",
            judge="j",
            policy_version="v2a",
            max_tokens=64,
        )
    )


def build_caches(tmp_path, **changes):
    for dataset, cache in (
        ("routing_v2_dev", "dev-v2-v2a"),
        ("routing_v1", "dev-v2a"),
        ("routing_v1_holdout", "hold-v2a"),
    ):
        items = load_items(f"evals/datasets/{dataset}.jsonl")
        write_cache(tmp_path, cache, items, **changes.get(cache, {}))


def test_router_labels_are_measured_from_the_recorded_small_answers(tmp_path):
    build_caches(tmp_path, **{"dev-v2-v2a": {"wrong": {DEV[0].id}}})
    examples = {e.item_id: e for e in router_examples(tmp_path)}
    assert examples[DEV[0].id].label == 0 and examples[DEV[1].id].label == 1
    assert len(examples) > 700


def test_router_refuses_to_mix_small_models(tmp_path):
    build_caches(tmp_path, **{"dev-v2a": {"small_model": "slm:other"}})
    with pytest.raises(ValueError, match="another small model"):
        router_examples(tmp_path)


def test_router_needs_collected_caches_but_author_labels_do_not(tmp_path):
    with pytest.raises(FileNotFoundError):
        router_examples(tmp_path)
    author = router_examples(tmp_path, label="author")
    assert Counter(e.label for e in author if e.source == "routing_v2_dev") == {1: 300, 0: 300}
    with pytest.raises(ValueError, match="label must be"):
        router_examples(tmp_path, label="guess")
