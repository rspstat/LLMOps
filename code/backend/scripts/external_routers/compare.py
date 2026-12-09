"""Compare our judge with RouteLLM's BERT router and LiteLLM's complexity classifier.

    uv run python -m scripts.external_routers.compare

Everything is replayed from files: the cached model answers (`evals/cache`) and the scores the two
tools gave every prompt (`evals/external_scores/routing_v2.json`, made by `score.py` in a separate
environment). No model is called and neither package is needed here.

Every router is reduced to one number per prompt, "how much it wants the strong model", and
sends the prompts above a threshold to the frontier model:

  jev                1 - p(easy) from Jev with policy v2a (the judge this project uses)
  routellm_bert      RouteLLM's BERT router (trained on Chatbot Arena preference data)
  litellm_heuristic  LiteLLM's default complexity score
  oracle             sends to the frontier model exactly when the small model is wrong (an upper
                     bound nobody can reach; it shows how much room there is)
  random             sends a random share (the expected value, a straight line between the
                     small-only and frontier-only results)

Three views, all with the small model's real answers:

  1. ranking quality (AUC): how well the score separates prompts the small model gets right from
     the ones it gets wrong, independent of any threshold;
  2. accuracy and saving when each router sends the same share of prompts to the frontier model;
  3. a threshold chosen on the development set for an accuracy floor (cheapest threshold whose
     one-sided 95% Wilson lower bound reaches the floor, the rule `evals.recommend` uses), then
     measured once on the holdout set.

Jev's own router also applies code rules first (long prompts and keywords go to the frontier model
without asking); the Jev rows here use the Jev score alone, so they differ slightly from `hybrid@τ`.
"""

import argparse
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from evals.cache import CachedItem, EvalCache
from evals.compare import ranking_auc
from evals.recommend import lower_bound
from evals.replay import usable_items
from evals.schema import EvalItem, load_items
from evals.scorers import RuleScorer, Scorer

DEFAULT_SCORES = Path("evals/external_scores/routing_v2.json")
DEFAULT_SHARES = (0.10, 0.21, 0.30, 0.50)
DEFAULT_FLOORS = (0.95, 0.92, 0.90)
ACCURACY_TARGETS = (0.92, 0.94, 0.95)
CONFIDENCE = 0.95
ROUTERS = ("jev", "routellm_bert", "litellm_heuristic")


@dataclass(frozen=True, slots=True)
class Row:
    """One prompt with what each model did on it."""

    item_id: str
    lang: str
    small_ok: bool
    frontier_ok: bool
    small_cost: float
    frontier_cost: float
    judge_cost: float  # Jev call cost; the other routers run locally for free


@dataclass(frozen=True, slots=True)
class Point:
    accuracy: float
    lower: float
    saving: float
    frontier_share: float


def build_rows(
    items: Sequence[EvalItem], cached: Mapping[str, CachedItem], scorer: Scorer
) -> list[Row]:
    rows = []
    for item in usable_items(items, cached).items:
        record = cached[item.id]
        rows.append(
            Row(
                item_id=item.id,
                lang=item.lang,
                small_ok=scorer.score(item, record.small.content) is True,
                frontier_ok=scorer.score(item, record.frontier.content) is True,
                small_cost=record.small.cost_usd,
                frontier_cost=record.frontier.cost_usd,
                judge_cost=record.judge.cost_usd if record.judge.error is None else 0.0,
            )
        )
    return rows


def jev_scores(rows: Sequence[Row], cached: Mapping[str, CachedItem]) -> dict[str, float]:
    """Hardness from Jev: 1 - p(easy). A failed judgement counts as hard (the cautious side)."""
    out = {}
    for row in rows:
        call = cached[row.item_id].judge
        out[row.item_id] = 1.0 - call.probabilities.get("easy", 0.0) if call.error is None else 1.0
    return out


def measure(
    rows: Sequence[Row], frontier_ids: set[str], *, with_judge_cost: bool, baseline: float
) -> Point:
    correct = cost = 0.0
    for row in rows:
        to_frontier = row.item_id in frontier_ids
        correct += row.frontier_ok if to_frontier else row.small_ok
        cost += row.frontier_cost if to_frontier else row.small_cost
        cost += row.judge_cost if with_judge_cost else 0.0
    n = len(rows)
    return Point(
        accuracy=correct / n,
        lower=lower_bound(int(correct), n, CONFIDENCE),
        saving=1 - cost / baseline if baseline else 0.0,
        frontier_share=len(frontier_ids) / n,
    )


def all_frontier_cost(rows: Sequence[Row]) -> float:
    return sum(r.frontier_cost for r in rows)


def top_share(scores: Mapping[str, float], rows: Sequence[Row], share: float) -> set[str]:
    """The `share` of prompts with the highest scores (ties broken by file order)."""
    k = round(share * len(rows))
    order = sorted(range(len(rows)), key=lambda i: (-scores[rows[i].item_id], i))
    return {rows[i].item_id for i in order[:k]}


def above(scores: Mapping[str, float], rows: Sequence[Row], threshold: float) -> set[str]:
    return {r.item_id for r in rows if scores[r.item_id] >= threshold}


def ranking_quality(scores: Mapping[str, float], rows: Sequence[Row]) -> float | None:
    """Chance that a prompt the small model gets right scores as easier than one it gets wrong."""
    return ranking_auc([(-scores[r.item_id], r.small_ok) for r in rows])


def ranking_quality_by_language(
    scores: Mapping[str, float], rows: Sequence[Row]
) -> dict[str, float | None]:
    return {
        lang: ranking_quality(scores, [r for r in rows if r.lang == lang])
        for lang in sorted({r.lang for r in rows})
    }


def oracle_ids(rows: Sequence[Row]) -> set[str]:
    return {r.item_id for r in rows if not r.small_ok}


def random_point(rows: Sequence[Row], share: float, baseline: float) -> Point:
    """Expected result of sending a random `share` to the frontier model."""
    n = len(rows)
    small_acc = sum(r.small_ok for r in rows) / n
    front_acc = sum(r.frontier_ok for r in rows) / n
    cost = sum((1 - share) * r.small_cost + share * r.frontier_cost for r in rows)
    accuracy = (1 - share) * small_acc + share * front_acc
    return Point(
        accuracy, lower_bound(round(accuracy * n), n, CONFIDENCE), 1 - cost / baseline, share
    )


@dataclass(frozen=True, slots=True)
class Chosen:
    threshold: float
    dev: Point


def choose_threshold(
    scores: Mapping[str, float], rows: Sequence[Row], floor: float, *, with_judge_cost: bool
) -> Chosen | None:
    """Cheapest threshold whose lower bound reaches `floor` (ties: the more cautious one)."""
    baseline = all_frontier_cost(rows)
    best: Chosen | None = None
    for threshold in sorted({scores[r.item_id] for r in rows}) + [math.inf]:
        point = measure(
            rows, above(scores, rows, threshold), with_judge_cost=with_judge_cost, baseline=baseline
        )
        if point.lower < floor:
            continue
        if best is None or point.saving > best.dev.saving + 1e-12:
            best = Chosen(threshold, point)
    return best


def best_saving_at_accuracy(
    scores: Mapping[str, float], rows: Sequence[Row], target: float, *, with_judge_cost: bool
) -> Point | None:
    """The largest saving among thresholds whose accuracy is at least `target` (None if none).

    The threshold is picked on the same rows it is measured on, so this is an optimistic envelope.
    It is applied to every router alike, which makes it a fair way to read the curves against each
    other, and it charges Jev its judge calls.
    """
    baseline = all_frontier_cost(rows)
    best: Point | None = None
    for threshold in sorted({scores[r.item_id] for r in rows}) + [math.inf]:
        point = measure(
            rows, above(scores, rows, threshold), with_judge_cost=with_judge_cost, baseline=baseline
        )
        if point.accuracy + 1e-12 >= target and (best is None or point.saving > best.saving):
            best = point
    return best


def random_at_accuracy(rows: Sequence[Row], target: float) -> Point | None:
    """Random routing reaches `target` by sending this share to the frontier model."""
    n = len(rows)
    small_acc = sum(r.small_ok for r in rows) / n
    front_acc = sum(r.frontier_ok for r in rows) / n
    if target > front_acc:
        return None
    share = 0.0 if target <= small_acc else (target - small_acc) / (front_acc - small_acc)
    return random_point(rows, share, all_frontier_cost(rows))


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def render_point(p: Point) -> str:
    return f"{pct(p.accuracy)} ({pct(p.lower)}), {pct(p.saving)}"


def report(
    name: str,
    rows: Sequence[Row],
    scores: Mapping[str, Mapping[str, float]],
    shares: Sequence[float],
) -> list[str]:
    baseline = all_frontier_cost(rows)
    small = measure(rows, set(), with_judge_cost=False, baseline=baseline)
    front = measure(rows, {r.item_id for r in rows}, with_judge_cost=False, baseline=baseline)
    lines = [
        f"### {name} ({len(rows)}문항)",
        "",
        f"소형 단독 {render_point(small)}, 상용 단독 {render_point(front)}. "
        "표의 값은 `정확도 (하한), 상용 단독 대비 절감`이다.",
        "",
        "| 라우터 | AUC | " + " | ".join(f"상용 {pct(s)}" for s in shares) + " |",
        "|---|---|" + "---|" * len(shares),
    ]
    for router in ROUTERS:
        auc = ranking_quality(scores[router], rows)
        cells = [
            render_point(
                measure(
                    rows,
                    top_share(scores[router], rows, share),
                    with_judge_cost=router == "jev",
                    baseline=baseline,
                )
            )
            for share in shares
        ]
        lines.append(f"| {router} | {auc:.3f} | " + " | ".join(cells) + " |")
    lines.append(
        "| random (기댓값) | 0.500 | "
        + " | ".join(render_point(random_point(rows, s, baseline)) for s in shares)
        + " |"
    )
    lines += [
        "",
        "같은 정확도를 내면서 낼 수 있는 가장 큰 절감 (임계값을 이 데이터에서 고른 낙관적 상한):",
        "",
    ]
    lines += ["| 라우터 | " + " | ".join(f"정확도 {pct(t)} 이상" for t in ACCURACY_TARGETS) + " |"]
    lines += ["|---|" + "---|" * len(ACCURACY_TARGETS)]
    for router in ROUTERS:
        cells = []
        for target in ACCURACY_TARGETS:
            best = best_saving_at_accuracy(
                scores[router], rows, target, with_judge_cost=router == "jev"
            )
            cells.append(
                "-" if best is None else f"{pct(best.saving)} (상용 {pct(best.frontier_share)})"
            )
        lines.append(f"| {router} | " + " | ".join(cells) + " |")
    cells = []
    for target in ACCURACY_TARGETS:
        point = random_at_accuracy(rows, target)
        cells.append(
            "-" if point is None else f"{pct(point.saving)} (상용 {pct(point.frontier_share)})"
        )
    lines.append("| random (기댓값) | " + " | ".join(cells) + " |")
    oracle = measure(rows, oracle_ids(rows), with_judge_cost=False, baseline=baseline)
    lines += [
        "",
        f"상한(oracle): 소형이 틀린 문항만 상용으로 보내면 상용 {pct(oracle.frontier_share)}에서 "
        f"{render_point(oracle)}. 어떤 라우터도 이를 넘을 수 없다.",
        "",
        "AUC를 언어별로 나누면(0.5가 우연 수준):",
        "",
    ]
    langs = sorted({r.lang for r in rows})
    lines += ["| 라우터 | " + " | ".join(langs) + " |", "|---|" + "---|" * len(langs)]
    for router in ROUTERS:
        by_lang = ranking_quality_by_language(scores[router], rows)
        lines.append(f"| {router} | " + " | ".join(f"{by_lang[lang]:.3f}" for lang in langs) + " |")
    return lines


def threshold_section(
    dev_rows: Sequence[Row],
    hold_rows: Sequence[Row],
    dev_scores: Mapping[str, Mapping[str, float]],
    hold_scores: Mapping[str, Mapping[str, float]],
    floors: Sequence[float],
) -> list[str]:
    hold_baseline = all_frontier_cost(hold_rows)
    lines = [
        "### 개발용에서 고른 임계값을 보류에 한 번 적용",
        "",
        "| 목표 | 라우터 | 임계값 | 개발용 | 보류 | 판정 |",
        "|---|---|---|---|---|---|",
    ]
    for floor in floors:
        for router in ROUTERS:
            with_cost = router == "jev"
            chosen = choose_threshold(
                dev_scores[router], dev_rows, floor, with_judge_cost=with_cost
            )
            if chosen is None or math.isinf(chosen.threshold) and chosen.dev.saving <= 0:
                lines.append(f"| {pct(floor)} | {router} | - | 기준을 넘는 임계값 없음 | - | - |")
                continue
            held = measure(
                hold_rows,
                above(hold_scores[router], hold_rows, chosen.threshold),
                with_judge_cost=with_cost,
                baseline=hold_baseline,
            )
            verdict = "통과" if held.lower >= floor else "불합격"
            lines.append(
                f"| {pct(floor)} | {router} | {chosen.threshold:.3f} | {render_point(chosen.dev)} "
                f"| {render_point(held)} | {verdict} |"
            )
    return lines


def load_scores(path: Path) -> dict[str, dict[str, float]]:
    data = json.loads(path.read_text(encoding="utf-8"))["scores"]
    return {name: data[name] for name in ("routellm_bert", "litellm_heuristic")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--scores", type=Path, default=DEFAULT_SCORES)
    parser.add_argument("--cache-dir", default="evals/cache")
    parser.add_argument("--dev-dataset", default="evals/datasets/routing_v2_dev.jsonl")
    parser.add_argument("--hold-dataset", default="evals/datasets/routing_v2_holdout.jsonl")
    parser.add_argument("--dev-cache", default="dev-v2-v2a")
    parser.add_argument("--hold-cache", default="hold-v2-v2a")
    parser.add_argument("--shares", default=",".join(str(s) for s in DEFAULT_SHARES))
    parser.add_argument("--floors", default=",".join(str(f) for f in DEFAULT_FLOORS))
    args = parser.parse_args()

    external = load_scores(args.scores)
    scorer = RuleScorer()
    shares = [float(s) for s in args.shares.split(",")]
    floors = [float(f) for f in args.floors.split(",")]

    sets = {}
    for name, dataset, cache_name in (
        ("개발용", args.dev_dataset, args.dev_cache),
        ("보류", args.hold_dataset, args.hold_cache),
    ):
        cached = EvalCache(args.cache_dir, cache_name).load()
        rows = build_rows(load_items(dataset), cached, scorer)
        scores = {"jev": jev_scores(rows, cached), **external}
        missing = [r.item_id for r in rows if r.item_id not in external["routellm_bert"]]
        if missing:
            raise SystemExit(f"{len(missing)} prompts have no external scores; rerun score.py")
        sets[name] = (rows, scores)

    out: list[str] = []
    for name, (rows, scores) in sets.items():
        out += report(name, rows, scores, shares) + [""]
    (dev_rows, dev_scores), (hold_rows, hold_scores) = sets["개발용"], sets["보류"]
    out += threshold_section(dev_rows, hold_rows, dev_scores, hold_scores, floors)
    print("\n".join(out))


if __name__ == "__main__":
    main()
