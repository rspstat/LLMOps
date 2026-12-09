"""Compare a reviewer's answers with the AI-written labels and references.

    uv run python -m scripts.label_review.analyze --results evals/review/sheet_filled.csv

`--results` is the sheet from `sample.py` (a .csv, or the Excel version, which needs openpyxl:
`uv run --with openpyxl python -m ...`) with `reference_ok` and `difficulty` filled in. The
sample is rebuilt from the same seed, so the AI's labels are looked up here, not stored in the
sheet.
Rows left empty are counted as not reviewed and left out of every rate.
"""

import argparse
import csv
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from evals.metrics import wilson_interval
from evals.schema import EvalItem
from scripts.label_review.sample import DEFAULT_SEED, draw, reference_text

REFERENCE_WORDS = {
    "right": "right",
    "ok": "right",
    "o": "right",
    "맞음": "right",
    "맞다": "right",
    "wrong": "wrong",
    "x": "wrong",
    "틀림": "wrong",
    "틀리다": "wrong",
    "unclear": "unclear",
    "?": "unclear",
    "모호함": "unclear",
    "모호": "unclear",
}
DIFFICULTY_WORDS = {
    "easy": "easy",
    "e": "easy",
    "쉬움": "easy",
    "쉽다": "easy",
    "hard": "hard",
    "h": "hard",
    "어려움": "hard",
    "어렵다": "hard",
}


@dataclass(frozen=True, slots=True)
class Review:
    item: EvalItem
    set_name: str
    reference: str | None  # right / wrong / unclear, or None when left empty
    difficulty: str | None  # easy / hard, or None when left empty
    corrected_answer: str
    note: str


def normalize(value: str, words: dict[str, str], column: str, row: int) -> str | None:
    value = value.strip().lower()
    if not value:
        return None
    if value not in words:
        raise ValueError(f"row {row}: unknown value {value!r} in {column}")
    return words[value]


# The Excel sheet's header row, by the CSV column each one stands for.
EXCEL_HEADERS = {
    "번호": "no",
    "언어": "language",
    "질문": "prompt",
    "AI가 쓴 정답": "reference_answer",
    "난이도": "difficulty",
    "정답 판정": "reference_ok",
    "틀렸다면 맞는 정답": "correct_answer_if_wrong",
    "메모": "note",
}


def read_rows(results: Path) -> list[dict[str, str]]:
    if results.suffix.lower() != ".xlsx":
        with open(results, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise SystemExit(
            "reading .xlsx needs openpyxl: uv run --with openpyxl python -m ..."
        ) from exc
    sheet = load_workbook(results, read_only=True, data_only=True)["검토표"]
    table = list(sheet.iter_rows(values_only=True))
    columns = [EXCEL_HEADERS[str(name).strip()] for name in table[0]]
    return [
        {
            name: "" if value is None else str(value)
            for name, value in zip(columns, row, strict=True)
        }
        for row in table[1:]
        if any(value is not None for value in row)
    ]


def load_reviews(results: Path, seed: int = DEFAULT_SEED) -> list[Review]:
    sample = draw(seed)
    rows = read_rows(results)
    if len(rows) != len(sample):
        raise ValueError(f"expected {len(sample)} rows, found {len(rows)}")
    reviews = []
    for position, row in enumerate(rows, start=1):
        if row["no"].strip() != str(position):
            raise ValueError(f"row {position}: `no` is {row['no']!r}; do not reorder the sheet")
        set_name, item = sample[position - 1]
        if row["prompt"].strip() != item.prompt.strip():
            raise ValueError(f"row {position}: the prompt differs from the seed {seed} sample")
        reviews.append(
            Review(
                item=item,
                set_name=set_name,
                reference=normalize(row["reference_ok"], REFERENCE_WORDS, "reference_ok", position),
                difficulty=normalize(row["difficulty"], DIFFICULTY_WORDS, "difficulty", position),
                corrected_answer=row["correct_answer_if_wrong"].strip(),
                note=row["note"].strip(),
            )
        )
    return reviews


def cohen_kappa(pairs: list[tuple[str, str]]) -> float:
    """Agreement beyond chance between two raters (1 = identical, 0 = chance level)."""
    n = len(pairs)
    observed = sum(a == b for a, b in pairs) / n
    first = Counter(a for a, _ in pairs)
    second = Counter(b for _, b in pairs)
    expected = sum(first[k] * second[k] for k in first.keys() | second.keys()) / (n * n)
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def percent(x: float) -> str:
    return f"{100 * x:.1f}%"


def render(reviews: list[Review]) -> str:
    out = ["# 라벨 사람 검토 결과", ""]
    out.append(
        f"표본 {len(reviews)}건(직접 쓴 문항, 개발 {sum(r.set_name == 'dev' for r in reviews)}"
        f" + 보류 {sum(r.set_name == 'holdout' for r in reviews)}). 검토자에게 AI의 난이도 라벨은"
        " 보이지 않았다."
    )

    refs = [r for r in reviews if r.reference is not None]
    out += ["", "## 정답(reference)", ""]
    counts = Counter(r.reference for r in refs)
    out.append(
        f"검토 {len(refs)}건 중 맞음 {counts['right']}, 틀림 {counts['wrong']},"
        f" 모호함 {counts['unclear']}."
    )
    if refs:
        low, high = wilson_interval(counts["right"], len(refs))
        share = percent(counts["right"] / len(refs))
        out.append(f"맞음 비율 {share} (95% 구간 {percent(low)}~{percent(high)}).")
    problems = [r for r in refs if r.reference != "right"]
    if problems:
        out += ["", "| id | 판정 | AI의 정답 | 검토자의 정답 | 메모 |", "|---|---|---|---|---|"]
        for r in problems:
            out.append(
                f"| {r.item.id} | {r.reference} | {reference_text(r.item)} |"
                f" {r.corrected_answer} | {r.note} |"
            )

    diffs = [r for r in reviews if r.difficulty is not None]
    out += ["", "## 난이도 라벨", ""]
    if diffs:
        pairs = [(r.item.difficulty, r.difficulty) for r in diffs]
        agree = sum(a == b for a, b in pairs)
        low, high = wilson_interval(agree, len(pairs))
        out.append(
            f"검토 {len(diffs)}건 중 일치 {agree}건 ({percent(agree / len(pairs))},"
            f" 95% 구간 {percent(low)}~{percent(high)}). Cohen's kappa {cohen_kappa(pairs):.2f}."
        )
        matrix = Counter(pairs)
        out += [
            "",
            "| AI 라벨 \\ 검토자 | easy | hard |",
            "|---|---|---|",
            f"| easy | {matrix[('easy', 'easy')]} | {matrix[('easy', 'hard')]} |",
            f"| hard | {matrix[('hard', 'easy')]} | {matrix[('hard', 'hard')]} |",
            "",
            "| 카테고리 | 건수 | 일치 | 일치율 |",
            "|---|---|---|---|",
        ]
        for category in sorted({r.item.category for r in diffs}):
            group = [r for r in diffs if r.item.category == category]
            same = sum(r.item.difficulty == r.difficulty for r in group)
            out.append(f"| {category} | {len(group)} | {same} | {percent(same / len(group))} |")
        out += ["", "| id | AI 라벨 | 검토자 | 메모 |", "|---|---|---|---|"]
        out += [
            f"| {r.item.id} | {r.item.difficulty} | {r.difficulty} | {r.note} |"
            for r in diffs
            if r.item.difficulty != r.difficulty
        ]
    else:
        out.append("난이도를 채운 행이 없다.")

    out += [
        "",
        "## 읽는 법",
        "",
        "- 표본은 직접 쓴 문항 500건 중 100건이다. 코드로 만든 문항 500건은 검토하지 않았다.",
        "- 검토자는 한 명이다. 두 사람 이상의 일치율이 아니라 한 사람과 AI의 일치율이다.",
    ]
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--out", type=Path, help="write the markdown report here")
    args = parser.parse_args()
    text = render(load_reviews(args.results, args.seed))
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
