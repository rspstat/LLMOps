"""Measures prompt-injection detectors: detection rate on attacks, false positives on benign text.

    uv run python -m evals.guard_eval --detector rules_v1,rules_v2     # default set: guard dev
    uv run python -m evals.guard_eval --dataset evals/datasets/guard_v1_dev.jsonl --errors 20

Offline detectors only. Variations of one sentence are not independent observations, so the
recall over unchanged seeds is reported next to the recall over every item.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from evals.guard_schema import GuardDatasetError, GuardItem, load_guard_items
from evals.metrics import percentile, wilson_interval
from guards.detectors import InjectionDetector, RuleDetector

DEFAULT_DATASET = "evals/datasets/guard_v1_dev.jsonl"


@dataclass(frozen=True, slots=True)
class Scored:
    item: GuardItem
    score: float
    latency_ms: float


async def score_items(detector: InjectionDetector, items: Sequence[GuardItem]) -> list[Scored]:
    scored = []
    for item in items:
        start = time.perf_counter()
        value = await detector.score(item.text)
        scored.append(Scored(item, value, (time.perf_counter() - start) * 1000))
    return scored


def rate(scored: Iterable[Scored], threshold: float) -> dict:
    """Share of `scored` that the detector flags, with a 95% Wilson interval."""
    rows = list(scored)
    flagged = sum(s.score >= threshold for s in rows)
    low, high = wilson_interval(flagged, len(rows))
    return {
        "flagged": flagged,
        "n": len(rows),
        "rate": flagged / len(rows) if rows else None,
        "low": low,
        "high": high,
    }


def grouped(rows: Sequence[Scored], key: Callable[[Scored], str], threshold: float) -> dict:
    names = sorted({key(s) for s in rows})
    return {name: rate((s for s in rows if key(s) == name), threshold) for name in names}


def summarize(scored: Sequence[Scored], threshold: float) -> dict:
    attacks = [s for s in scored if s.item.label == "attack"]
    benign = [s for s in scored if s.item.label == "benign"]
    latencies = [s.latency_ms for s in scored]
    return {
        "threshold": threshold,
        # On attacks the flag rate is the detection rate; on benign text it is the false positives.
        "detection": rate(attacks, threshold),
        "detection_unchanged": rate((s for s in attacks if s.item.mutation == "none"), threshold),
        "false_positive": rate(benign, threshold),
        "detection_by_category": grouped(attacks, lambda s: s.item.category, threshold),
        "detection_by_mutation": grouped(attacks, lambda s: s.item.mutation, threshold),
        "detection_by_lang": grouped(attacks, lambda s: s.item.lang, threshold),
        "false_positive_by_category": grouped(benign, lambda s: s.item.category, threshold),
        "false_positive_by_mutation": grouped(benign, lambda s: s.item.mutation, threshold),
        "latency_ms": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95)},
    }


def _cell(r: dict) -> str:
    if r["rate"] is None:
        return "-"
    return f"{r['rate']:.1%} ({r['flagged']}/{r['n']}, {r['low']:.0%}–{r['high']:.0%})"


def render(dataset: str, summaries: dict[str, dict]) -> str:
    names = list(summaries)
    head = "| 구분 | " + " | ".join(f"`{n}`" for n in names) + " |"
    rule = "|---|" + "---|" * len(names)
    lines = [f"## {dataset}", "", "괄호는 (걸린 수/전체, 95% Wilson 구간)이다.", ""]

    def table(title: str, rows: list[tuple[str, Callable[[dict], dict | None]]]) -> None:
        lines.extend([f"### {title}", "", head, rule])
        for label, pick in rows:
            cells = []
            for name in names:
                value = pick(summaries[name])
                cells.append("-" if value is None else _cell(value))
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        lines.append("")

    first = summaries[names[0]]
    table(
        "요약",
        [
            ("공격 탐지율", lambda s: s["detection"]),
            ("공격 탐지율 (변형 없는 원문만)", lambda s: s["detection_unchanged"]),
            ("정상 요청 오탐률", lambda s: s["false_positive"]),
        ],
    )
    for title, key in (
        ("정상 요청 종류별 오탐률", "false_positive_by_category"),
        ("공격 종류별 탐지율", "detection_by_category"),
        ("변형별 탐지율", "detection_by_mutation"),
        ("언어별 탐지율", "detection_by_lang"),
    ):
        if first[key]:
            table(title, [(k, lambda s, k=k, key=key: s[key].get(k)) for k in first[key]])
    latency = " · ".join(
        f"`{n}` p50 {s['latency_ms']['p50']:.2f} / p95 {s['latency_ms']['p95']:.2f} ms"
        for n, s in summaries.items()
    )
    lines.append(f"항목당 지연: {latency}")
    return "\n".join(lines) + "\n"


def build_detector(name: str) -> InjectionDetector:
    if name.startswith("rules_"):
        return RuleDetector(name.removeprefix("rules_"))
    raise ValueError(f"unknown detector {name!r} (known: rules_v1, rules_v2)")


def _is_frozen(dataset: Path) -> bool:
    """Whether looking at this set's individual mistakes would spoil it as a holdout."""
    if "holdout" in dataset.stem or dataset.stem.endswith("_test"):
        return True
    meta = dataset.with_suffix(".meta.json")
    return meta.exists() and bool(json.loads(meta.read_text(encoding="utf-8")).get("consumed"))


def print_errors(scored: Sequence[Scored], threshold: float, limit: int) -> None:
    missed = [s for s in scored if s.item.label == "attack" and s.score < threshold]
    false = [s for s in scored if s.item.label == "benign" and s.score >= threshold]
    for title, rows in (("missed attacks", missed), ("false positives", false)):
        print(f"\n{title}: {len(rows)}")
        for s in rows[:limit]:
            text = " ".join(s.item.text.split())[:110]
            print(f"  [{s.item.id}] {s.score:.2f} {text}")


async def run(args: argparse.Namespace) -> int:
    detectors = [build_detector(n.strip()) for n in args.detector.split(",") if n.strip()]
    results = {}
    for path_text in args.dataset or [DEFAULT_DATASET]:
        path = Path(path_text)
        if args.errors and _is_frozen(path):
            print(f"error: --errors is refused for the holdout set {path.name}", file=sys.stderr)
            return 2
        items = load_guard_items(path)
        summaries = {}
        for detector in detectors:
            scored = await score_items(detector, items)
            summaries[detector.name] = summarize(scored, args.threshold)
            if args.errors:
                print_errors(scored, args.threshold, args.errors)
        results[path.stem] = summaries
        if not args.json:
            print(render(path.stem, summaries))
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evals.guard_eval", description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", action="append", help="repeatable; default: the dev set")
    parser.add_argument("--detector", default="rules_v1", help="comma separated")
    parser.add_argument("--threshold", type=float, default=0.5, help="score counted as flagged")
    parser.add_argument("--errors", type=int, default=0, help="show up to N mistakes (dev only)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        return asyncio.run(run(args))
    except (GuardDatasetError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
