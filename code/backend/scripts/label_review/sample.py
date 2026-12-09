"""Draw the sample a human reviews, and write it as a sheet that hides the AI's labels.

The routing dataset's difficulty labels and its typed reference answers were written by an AI and
never reviewed (`labels_reviewed: false` in the dataset meta files). This picks 100 hand-written
items, balanced over category and the AI's label, so a person can answer two questions without
seeing the AI's label: "is the reference right?" and "easy or hard?". `analyze` compares the two.

The draw is seeded, so `analyze` rebuilds the same sample and no answer key has to be stored.

    uv run python -m scripts.label_review.sample             # writes evals/review/sheet.csv
"""

import argparse
import csv
import random
from pathlib import Path

from evals.schema import EvalItem, load_items

DATASETS = Path("evals/datasets")
SOURCES = {"dev": "routing_v2_dev.jsonl", "holdout": "routing_v2_holdout.jsonl"}
DEFAULT_SEED = 20261210
DEFAULT_OUT = Path("evals/review/sheet.csv")
CATEGORIES = ("factual", "transform", "math", "classify", "reasoning")
DIFFICULTIES = ("easy", "hard")
# Per (category, AI label) cell: 6 from the dev set, 4 from the holdout set = 100 in total.
PER_CELL = {"dev": 6, "holdout": 4}

# The sheet has no `id`: ids spell out the category and the AI's label ("...-math-hard-man-01").
# Rows are matched by `no`, the position in the seeded draw.
SHEET_COLUMNS = [
    "no",
    "language",
    "prompt",
    "reference_answer",
    "reference_ok",  # filled by the reviewer: right / wrong / unclear
    "difficulty",  # filled by the reviewer: easy / hard
    "correct_answer_if_wrong",
    "note",
]


def is_hand_written(item: EvalItem) -> bool:
    return "-man-" in item.id


def draw(seed: int = DEFAULT_SEED, datasets: Path = DATASETS) -> list[tuple[str, EvalItem]]:
    """The sampled items as (set name, item), in the order shown to the reviewer."""
    rng = random.Random(seed)
    picked: list[tuple[str, EvalItem]] = []
    for set_name, file_name in SOURCES.items():
        items = [i for i in load_items(datasets / file_name) if is_hand_written(i)]
        for category in CATEGORIES:
            for difficulty in DIFFICULTIES:
                cell = [i for i in items if i.category == category and i.difficulty == difficulty]
                cell.sort(key=lambda i: i.id)  # a stable base order before the seeded draw
                for item in rng.sample(cell, PER_CELL[set_name]):
                    picked.append((set_name, item))
    rng.shuffle(picked)
    return picked


def reference_text(item: EvalItem) -> str:
    return " / ".join(item.reference)


def write_sheet(sample: list[tuple[str, EvalItem]], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig so Excel opens Korean text correctly.
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(SHEET_COLUMNS)
        for no, (_, item) in enumerate(sample, start=1):
            writer.writerow([no, item.lang, item.prompt, reference_text(item), "", "", "", ""])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    sample = draw(args.seed)
    write_sheet(sample, args.out)
    print(f"wrote {len(sample)} items to {args.out}")


if __name__ == "__main__":
    main()
