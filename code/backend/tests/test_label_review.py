import csv
from collections import Counter
from pathlib import Path

import pytest

from scripts.label_review import analyze, sample

BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _backend_cwd(monkeypatch):
    monkeypatch.chdir(BACKEND)


def test_draw_is_balanced_deterministic_and_hand_written_only():
    first = sample.draw()
    assert [i.id for _, i in first] == [i.id for _, i in sample.draw()]
    assert len(first) == 100 and len({i.id for _, i in first}) == 100
    assert all(sample.is_hand_written(i) for _, i in first)
    cells = Counter((i.category, i.difficulty) for _, i in first)
    assert set(cells.values()) == {10}
    assert Counter(s for s, _ in first) == {"dev": 60, "holdout": 40}
    assert [i.id for _, i in sample.draw(seed=1)] != [i.id for _, i in first]


def test_sheet_does_not_show_the_ai_difficulty(tmp_path):
    out = tmp_path / "sheet.csv"
    sample.write_sheet(sample.draw(), out)
    with open(out, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert list(rows[0]) == sample.SHEET_COLUMNS
    assert len(rows) == 100
    assert all(r["difficulty"] == "" and r["reference_ok"] == "" for r in rows)
    # Ids spell out the AI's label ("v2d-en-math-hard-man-01"), so no cell may contain one.
    assert all("-man-" not in cell for r in rows for cell in r.values())


def fill(tmp_path, answers):
    """Write a filled sheet; `answers(item) -> (reference_ok, difficulty)`."""
    path = tmp_path / "filled.csv"
    sample.write_sheet(sample.draw(), path)
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    drawn = [i for _, i in sample.draw()]
    for row, item in zip(rows, drawn, strict=True):
        row["reference_ok"], row["difficulty"] = answers(item)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=sample.SHEET_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_full_agreement_gives_kappa_one(tmp_path):
    path = fill(tmp_path, lambda item: ("맞음", item.difficulty))
    reviews = analyze.load_reviews(path)
    assert all(r.reference == "right" and r.difficulty == r.item.difficulty for r in reviews)
    report = analyze.render(reviews)
    assert "일치 100건 (100.0%" in report and "Cohen's kappa 1.00" in report


def test_disagreement_is_counted_and_listed(tmp_path):
    flip = {"easy": "어려움", "hard": "쉬움"}
    path = fill(tmp_path, lambda item: ("틀림", flip[item.difficulty]))
    report = analyze.render(analyze.load_reviews(path))
    assert "일치 0건" in report and "Cohen's kappa -1.00" in report
    assert "틀림 100" in report


def test_empty_rows_are_left_out_of_rates(tmp_path):
    path = fill(tmp_path, lambda item: ("", ""))
    report = analyze.render(analyze.load_reviews(path))
    assert "검토 0건" in report and "난이도를 채운 행이 없다" in report


def test_unknown_word_and_edited_prompt_are_rejected(tmp_path):
    path = fill(tmp_path, lambda item: ("maybe", "easy"))
    with pytest.raises(ValueError, match="unknown value"):
        analyze.load_reviews(path)

    path = fill(tmp_path, lambda item: ("right", "easy"))
    text = path.read_text(encoding="utf-8-sig")
    rows = list(csv.reader(text.splitlines()))
    rows[1][2] = rows[1][2] + " edited"
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    with pytest.raises(ValueError, match="prompt differs"):
        analyze.load_reviews(path)


def test_kappa_of_chance_level_is_zero():
    pairs = [("easy", "easy"), ("easy", "hard"), ("hard", "easy"), ("hard", "hard")]
    assert analyze.cohen_kappa(pairs) == 0.0


def test_excel_sheet_is_read_like_the_csv(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    drawn = [i for _, i in sample.draw()]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "검토표"
    ws.append(list(analyze.EXCEL_HEADERS))
    for no, item in enumerate(drawn, start=1):
        ws.append([no, item.lang, item.prompt, "x", "쉬움", "맞음", None, None])
    path = tmp_path / "filled.xlsx"
    wb.save(path)
    reviews = analyze.load_reviews(path)
    assert len(reviews) == 100
    assert {r.difficulty for r in reviews} == {"easy"} and {r.reference for r in reviews} == {
        "right"
    }
