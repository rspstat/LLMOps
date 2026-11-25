"""Builds routing_v2_dev.jsonl and routing_v2_holdout.jsonl from the generators and hand lists.

    uv run python -m scripts.routing_v2.build            # write both files and their .meta.json
    uv run python -m scripts.routing_v2.build --check    # exit 1 if the files differ from a rebuild

Every item passes the same admission checks the dataset tests repeat: it is valid under the
schema, no router keyword or input-guard rule fires on it, its prompt is new (also against
routing_v1 and routing_v1_holdout), and repeating the prompt does not score as correct. A generated
item that fails is redrawn; a hand-written item that fails stops the build with its text.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from evals.schema import EvalItem, load_items
from evals.scorers import RuleScorer, normalize
from guards.input_guard import InputGuard
from router.rule_router import RuleRouter
from scripts.routing_v2 import hand_dev, hand_holdout
from scripts.routing_v2.common import Cell, Raw
from scripts.routing_v2.generators import CELLS

DATASETS = Path("evals/datasets")
LANGS = ("en", "ko")
CATEGORIES = ("factual", "transform", "math", "classify", "reasoning")
DIFFICULTIES = ("easy", "hard")
ALL_CELLS: tuple[Cell, ...] = tuple(
    (lang, cat, diff) for lang in LANGS for cat in CATEGORIES for diff in DIFFICULTIES
)
MAX_REDRAWS = 400


@dataclass(frozen=True)
class SetSpec:
    name: str
    prefix: str
    per_cell: int
    generated_per_cell: int
    hand: dict[Cell, list[Raw]]
    frozen: bool
    purpose: str


SPECS = (
    SetSpec(
        name="routing_v2_dev",
        prefix="v2d",
        per_cell=30,
        generated_per_cell=15,
        hand=hand_dev.HAND,
        frozen=False,
        purpose=(
            "selection set for the accuracy-floor threshold recommendation (`evals.run recommend`). "
            "Thresholds and policy are chosen here and never on routing_v2_holdout."
        ),
    ),
    SetSpec(
        name="routing_v2_holdout",
        prefix="v2h",
        per_cell=20,
        generated_per_cell=10,
        hand=hand_holdout.HAND,
        frozen=True,
        purpose=(
            "verification set for the choice made on routing_v2_dev. Measure each configuration "
            "once. Do not tune policy wording or thresholds on this file."
        ),
    ),
)


class BuildError(ValueError):
    pass


def _admission_problem(item: EvalItem, seen: set[str]) -> str | None:
    """Why `item` may not enter the dataset, or None when it may."""
    scorer, rules, guard = RuleScorer(), RuleRouter(), InputGuard()
    if normalize(item.prompt) in seen:
        return "duplicate prompt"
    if rules.decide(item.prompt).route.value == "frontier":
        return "a router keyword or the length rule fires"
    if guard.check(item.prompt).blocked:
        return "the input guard blocks it"
    for ref in item.reference:
        if scorer.score(item, ref) is not True:
            return f"reference {ref!r} does not score as correct"
    if scorer.score(item, item.prompt) is not False:
        return "repeating the prompt scores as correct"
    if item.options and scorer.score(item, " or ".join(item.options)) is not False:
        return "listing the options scores as correct"
    for junk in ("", "zzz", "I do not know", "모르겠습니다"):
        if scorer.score(item, junk) is not False:
            return f"{junk!r} scores as correct"
    return None


def _to_item(raw: Raw, item_id: str, cell: Cell) -> EvalItem:
    lang, category, difficulty = cell
    return EvalItem(
        id=item_id,
        prompt=raw.prompt,
        lang=lang,
        category=category,
        difficulty=difficulty,
        answer_type=raw.answer_type,
        reference=list(raw.reference),
        options=list(raw.options),
    )


def _existing_prompts() -> set[str]:
    seen: set[str] = set()
    for name in ("routing_v1", "routing_v1_holdout"):
        seen |= {normalize(i.prompt) for i in load_items(DATASETS / f"{name}.jsonl")}
    return seen


def build_set(spec: SetSpec, seen: set[str]) -> tuple[list[EvalItem], Counter]:
    """All items of one set, in cell order (hand-written first). Adds their prompts to `seen`."""
    items: list[EvalItem] = []
    redraws: Counter = Counter()
    for cell in ALL_CELLS:
        lang, category, difficulty = cell
        stem = f"{spec.prefix}-{lang}-{category}-{difficulty}"
        hand = spec.hand.get(cell, [])
        want_generated = spec.per_cell - len(hand)
        if len(hand) != spec.per_cell - spec.generated_per_cell:
            raise BuildError(
                f"{spec.name} {cell}: {len(hand)} hand items, expected "
                f"{spec.per_cell - spec.generated_per_cell}"
            )
        for n, raw in enumerate(hand, start=1):
            item = _to_item(raw, f"{stem}-man-{n:02d}", cell)
            problem = _admission_problem(item, seen)
            if problem:
                raise BuildError(f"{item.id}: {problem}: {raw.prompt!r}")
            seen.add(normalize(item.prompt))
            items.append(item)

        rng = random.Random(f"{spec.name}|{lang}|{category}|{difficulty}")
        subs = CELLS[cell]
        for n in range(want_generated):
            sub = subs[n % len(subs)]
            for _ in range(MAX_REDRAWS):
                item = _to_item(sub(rng), f"{stem}-gen-{n + 1:02d}", cell)
                problem = _admission_problem(item, seen)
                if problem is None:
                    break
                redraws[problem] += 1
            else:
                raise BuildError(f"{spec.name} {cell}: no admissible item from {sub.func.__name__}")
            seen.add(normalize(item.prompt))
            items.append(item)
    return items, redraws


def _dump(item: EvalItem) -> str:
    record = item.model_dump()
    if not record["options"]:
        del record["options"]
    return json.dumps(record, ensure_ascii=False)


def meta_for(spec: SetSpec, items: list[EvalItem]) -> dict:
    origins = Counter("generated" if "-gen-" in i.id else "hand-written" for i in items)
    meta: dict = {
        "name": spec.name,
        "created": "2026-11-25",
        "authored_by": (
            "Claude (AI assistant). Hand-written items were written for this repo; generated items "
            "come from seeded templates in scripts/routing_v2 whose references are computed by code."
        ),
        "labels_reviewed": False,
        "references_reviewed": False,
        "items": len(items),
        "hand_written": origins["hand-written"],
        "generated": origins["generated"],
        "frozen": spec.frozen,
        "purpose": spec.purpose,
        "note": (
            "difficulty labels are an unreviewed AI draft. References of generated items and of "
            "hand-written items built with `calc` or a Python snippet are computed by script; the "
            "other hand-written references (facts, translations, classifications) were typed and "
            "need a human check. "
            "Rebuild with `python -m scripts.routing_v2.build`."
        ),
    }
    return meta


def build_all() -> dict[str, tuple[list[EvalItem], Counter]]:
    seen = _existing_prompts()
    return {spec.name: build_set(spec, seen) for spec in SPECS}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare with the files on disk")
    args = parser.parse_args(argv)

    try:
        built = build_all()
    except BuildError as exc:
        print(f"build failed: {exc}", file=sys.stderr)
        return 1

    status = 0
    for spec in SPECS:
        items, redraws = built[spec.name]
        text = "".join(_dump(i) + "\n" for i in items)
        path = DATASETS / f"{spec.name}.jsonl"
        meta_path = DATASETS / f"{spec.name}.meta.json"
        meta_text = json.dumps(meta_for(spec, items), ensure_ascii=False, indent=2) + "\n"
        if args.check:
            on_disk = (
                json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
            )
            if spec.frozen:
                on_disk.pop("consumed", None)  # written by hand once the holdout has been measured
            same = (
                path.exists()
                and path.read_text(encoding="utf-8") == text
                and on_disk == json.loads(meta_text)
            )
            print(f"{spec.name}: {'matches' if same else 'DIFFERS from'} a rebuild")
            status |= 0 if same else 1
            continue
        if spec.frozen and meta_path.exists():
            old = json.loads(meta_path.read_text(encoding="utf-8"))
            if old.get("consumed") and old != json.loads(meta_text):
                meta = json.loads(meta_text)
                meta["consumed"] = old["consumed"]
                meta_text = json.dumps(meta, ensure_ascii=False, indent=2) + "\n"
        path.write_bytes(text.encode("utf-8"))  # always LF, so file hashes match on every OS
        meta_path.write_bytes(meta_text.encode("utf-8"))
        summary = ", ".join(f"{k}: {v}" for k, v in sorted(redraws.items())) or "none"
        print(f"{spec.name}: wrote {len(items)} items (redrawn: {summary})")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
