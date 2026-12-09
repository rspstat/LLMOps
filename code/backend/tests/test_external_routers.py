import json
import math

import pytest

from evals.cache import CachedItem, CallRecord, JudgeCall
from evals.schema import EvalItem
from evals.scorers import RuleScorer
from scripts.external_routers import compare as ext


def row(item_id, small_ok, frontier_ok=True, *, lang="en", judge=0.0):
    return ext.Row(item_id, lang, small_ok, frontier_ok, 1.0, 10.0, judge)


def rows_of(small_flags):
    return [row(f"r{i}", ok) for i, ok in enumerate(small_flags)]


def test_top_share_takes_the_highest_scores_and_breaks_ties_by_file_order():
    rows = rows_of([True] * 5)
    scores = {"r0": 0.1, "r1": 0.9, "r2": 0.9, "r3": 0.5, "r4": 0.1}
    assert ext.top_share(scores, rows, 0.4) == {"r1", "r2"}
    assert ext.top_share(scores, rows, 0.2) == {"r1"}  # tie: the earlier row first
    assert ext.top_share(scores, rows, 0.0) == set()
    assert ext.top_share(scores, rows, 1.0) == {r.item_id for r in rows}


def test_measure_counts_the_chosen_model_per_row_and_charges_the_judge_only_when_asked():
    rows = [row("a", small_ok=False, judge=0.5), row("b", small_ok=True, judge=0.5)]
    baseline = ext.all_frontier_cost(rows)
    assert baseline == 20.0
    point = ext.measure(rows, {"a"}, with_judge_cost=False, baseline=baseline)
    assert point.accuracy == 1.0 and point.frontier_share == 0.5
    assert point.saving == pytest.approx(1 - (10.0 + 1.0) / 20.0)
    with_judge = ext.measure(rows, {"a"}, with_judge_cost=True, baseline=baseline)
    assert with_judge.saving == pytest.approx(1 - (10.0 + 1.0 + 1.0) / 20.0)


def test_random_point_runs_from_small_only_to_frontier_only():
    rows = rows_of([True, False, True, False])
    baseline = ext.all_frontier_cost(rows)
    start, end = ext.random_point(rows, 0.0, baseline), ext.random_point(rows, 1.0, baseline)
    assert start.accuracy == 0.5 and start.saving == pytest.approx(0.9)
    assert end.accuracy == 1.0 and end.saving == pytest.approx(0.0)
    assert ext.random_point(rows, 0.5, baseline).accuracy == pytest.approx(0.75)


def test_ranking_quality_is_one_for_a_perfect_score_and_zero_for_a_reversed_one():
    rows = rows_of([True, True, False, False])
    good = {"r0": 0.1, "r1": 0.2, "r2": 0.8, "r3": 0.9}  # wrong items score as harder
    bad = {"r0": 0.9, "r1": 0.8, "r2": 0.2, "r3": 0.1}
    assert ext.ranking_quality(good, rows) == 1.0
    assert ext.ranking_quality(bad, rows) == 0.0
    assert ext.ranking_quality({r.item_id: 0.5 for r in rows}, rows) == 0.5


def test_ranking_quality_by_language_splits_the_rows():
    rows = [
        row("a", True, lang="en"),
        row("b", False, lang="en"),
        row("c", True, lang="ko"),
        row("d", False, lang="ko"),
    ]
    scores = {"a": 0.1, "b": 0.9, "c": 0.9, "d": 0.1}
    assert ext.ranking_quality_by_language(scores, rows) == {"en": 1.0, "ko": 0.0}


def test_oracle_sends_exactly_the_items_the_small_model_gets_wrong():
    rows = rows_of([True, False, True, False])
    assert ext.oracle_ids(rows) == {"r1", "r3"}


def test_choose_threshold_takes_the_cheapest_threshold_that_clears_the_floor():
    # 200 rows; the small model is wrong on the 20 hardest. A perfect score finds them.
    rows = rows_of([True] * 180 + [False] * 20)
    scores = {r.item_id: i / 200 for i, r in enumerate(rows)}
    chosen = ext.choose_threshold(scores, rows, 0.95, with_judge_cost=False)
    assert chosen is not None and chosen.dev.lower >= 0.95
    # Sending only the wrong 10% to the frontier model already reaches 100% accuracy, so the
    # cheapest passing threshold keeps most of the saving.
    assert chosen.dev.saving > 0.8
    assert chosen.threshold == pytest.approx(180 / 200) or chosen.dev.accuracy >= 0.95


def test_choose_threshold_returns_none_when_the_frontier_model_itself_is_below_the_floor():
    rows = [row(f"r{i}", False, frontier_ok=(i % 2 == 0)) for i in range(100)]
    scores = {r.item_id: float(i) for i, r in enumerate(rows)}
    assert ext.choose_threshold(scores, rows, 0.99, with_judge_cost=False) is None


def test_threshold_infinity_means_nothing_goes_to_the_frontier_model():
    rows = rows_of([True] * 4)
    scores = {r.item_id: 0.5 for r in rows}
    assert ext.above(scores, rows, math.inf) == set()
    assert ext.above(scores, rows, 0.5) == {r.item_id for r in rows}


def make_item(item_id):
    return EvalItem(
        id=item_id,
        prompt="2+2? Answer with only the number.",
        lang="en",
        category="math",
        difficulty="easy",
        answer_type="number",
        reference=["4"],
    )


def cached(item_id, small, frontier, *, p_easy=0.9, judge_error=None):
    return CachedItem(
        item_id=item_id,
        key="k",
        small=CallRecord(content=small, cost_usd=0.001),
        frontier=CallRecord(content=frontier, cost_usd=0.01),
        judge=JudgeCall(
            choice=None if judge_error else "easy",
            probabilities={} if judge_error else {"easy": p_easy, "hard": 1 - p_easy},
            error=judge_error,
            cost_usd=0.0001,
        ),
    )


def test_rows_and_jev_scores_come_from_the_cache_and_a_failed_judgement_counts_as_hard():
    items = [make_item("a"), make_item("b"), make_item("c")]
    records = {
        "a": cached("a", "4", "4", p_easy=0.9),
        "b": cached("b", "5", "4", p_easy=0.2),
        "c": cached("c", "4", "4", judge_error="down"),
    }
    rows = ext.build_rows(items, records, RuleScorer())
    assert [(r.item_id, r.small_ok, r.frontier_ok) for r in rows] == [
        ("a", True, True),
        ("b", False, True),
        ("c", True, True),
    ]
    assert rows[2].judge_cost == 0.0 and rows[0].judge_cost == 0.0001
    scores = ext.jev_scores(rows, records)
    assert scores["a"] == pytest.approx(0.1) and scores["b"] == pytest.approx(0.8)
    assert scores["c"] == 1.0


def test_load_scores_reads_the_two_external_routers(tmp_path):
    path = tmp_path / "scores.json"
    path.write_text(
        json.dumps(
            {
                "meta": {},
                "scores": {
                    "routellm_bert": {"a": 0.3},
                    "litellm_heuristic": {"a": -0.1},
                    "litellm_tier": {"a": "SIMPLE"},
                },
            }
        ),
        encoding="utf-8",
    )
    assert ext.load_scores(path) == {
        "routellm_bert": {"a": 0.3},
        "litellm_heuristic": {"a": -0.1},
    }


def test_the_saved_scores_cover_every_prompt_of_both_datasets():
    """The committed score file must match the datasets it was made from (file hashes)."""
    from pathlib import Path

    from scripts.external_routers.score import DATASETS, dataset_hash, read_prompts

    root = Path(__file__).resolve().parent.parent
    saved = json.loads((root / ext.DEFAULT_SCORES).read_text(encoding="utf-8"))
    prompts = read_prompts(root / "evals/datasets")
    assert set(saved["scores"]["routellm_bert"]) == set(prompts)
    assert set(saved["scores"]["litellm_heuristic"]) == set(prompts)
    for name in DATASETS:
        assert saved["meta"]["datasets"][name] == dataset_hash(root / "evals/datasets" / name)


def test_best_saving_at_accuracy_takes_the_cheapest_point_that_reaches_the_target():
    # The small model is wrong on the 2 hardest of 10; a perfect score finds them.
    rows = rows_of([True] * 8 + [False] * 2)
    scores = {r.item_id: float(i) for i, r in enumerate(rows)}
    best = ext.best_saving_at_accuracy(scores, rows, 1.0, with_judge_cost=False)
    assert best is not None and best.accuracy == 1.0 and best.frontier_share == 0.2
    assert best.saving == pytest.approx(1 - (8 * 1.0 + 2 * 10.0) / 100.0)
    # Everyone to the small model reaches 0.8, and costs the least.
    low = ext.best_saving_at_accuracy(scores, rows, 0.8, with_judge_cost=False)
    assert low is not None and low.frontier_share == 0.0
    # The judge's call cost is taken off the saving when asked.
    judged = [row(r.item_id, r.small_ok, judge=2.0) for r in rows]
    with_cost = ext.best_saving_at_accuracy(scores, judged, 1.0, with_judge_cost=True)
    assert with_cost.saving == pytest.approx(best.saving - 20.0 / 100.0)


def test_best_saving_is_none_when_no_threshold_reaches_the_target():
    rows = [row(f"r{i}", False, frontier_ok=False) for i in range(5)]
    scores = {r.item_id: float(i) for i, r in enumerate(rows)}
    assert ext.best_saving_at_accuracy(scores, rows, 0.5, with_judge_cost=False) is None


def test_random_at_accuracy_sends_just_enough_to_the_frontier_model():
    rows = rows_of([True, False, True, False])  # small 50%, frontier 100%
    point = ext.random_at_accuracy(rows, 0.75)
    assert point is not None and point.frontier_share == pytest.approx(0.5)
    assert ext.random_at_accuracy(rows, 0.4).frontier_share == 0.0
    assert ext.random_at_accuracy([row("x", True, frontier_ok=False)], 0.9) is None
