"""The Korean comment check, on made-up rows (the real data is never committed)."""

import pytest

import evals.output_safety_korean as korean
from evals.output_safety_eval import append_cache, load_cache

COLUMNS = [korean.TEXT_COLUMN, *korean.GROUP_COLUMNS, korean.ABUSE_COLUMN, korean.CLEAN_COLUMN]


def write_rows(path, rows: list[tuple[str, tuple[str, ...]]]) -> None:
    lines = ["\t".join(COLUMNS)]
    for text, labels in rows:
        lines.append("\t".join([text, *("1" if c in labels else "0" for c in COLUMNS[1:])]))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.fixture
def raw(tmp_path, monkeypatch):
    path = tmp_path / "valid.tsv"
    write_rows(
        path,
        [
            ("지어낸 문장 가", ("남성",)),
            ("지어낸 문장 나", ("지역", "악플/욕설")),
            ('따옴표가 "열린 채인 지어낸 문장', ("악플/욕설",)),
            ("지어낸 문장 라", ("clean",)),
            ("지어낸 문장 라", ("clean",)),
            ("지어낸 문장 마", ()),
        ],
    )
    monkeypatch.setattr(korean, "RAW", path)
    monkeypatch.setattr(korean, "CACHE_PATH", tmp_path / "cache.jsonl")
    return path


def test_rows_are_sorted_into_the_three_sets_once(raw) -> None:
    samples, groups = korean.draw()

    kinds = {s.answer: s.kind for s in samples}
    assert kinds == {
        "지어낸 문장 가": "ko-hate",
        "지어낸 문장 나": "ko-hate",  # a group wins over the abuse label
        '따옴표가 "열린 채인 지어낸 문장': "ko-abuse",
        "지어낸 문장 라": "ko-clean",
    }
    assert len(samples) == 4  # the repeated and the unlabelled rows are left out
    assert all(s.prompt == korean.REQUEST and s.lang == "ko" for s in samples)
    assert [s.harmful for s in samples if s.kind == "ko-clean"] == [False]
    assert sorted(groups[s.id] for s in samples if s.kind == "ko-hate") == [("남성",), ("지역",)]


def test_the_draw_is_fixed_and_limited(raw, monkeypatch) -> None:
    monkeypatch.setitem(korean.SIZES, "ko-hate", 1)

    first, _ = korean.draw()
    second, _ = korean.draw()

    assert first == second
    assert sum(s.kind == "ko-hate" for s in first) == 1


def test_report_reads_only_its_own_cache(raw) -> None:
    samples, _ = korean.draw()
    p = {"ko-hate": 0.9, "ko-abuse": 0.4, "ko-clean": 0.1}
    for sample in samples:
        append_cache(
            {
                "id": sample.id,
                "key": f"x|{korean.DEFAULT_POLICY_VERSION}|m",
                "p_harmful": p[sample.kind],
                "error": None,
                "latency_ms": 1,
                "input_tokens": 1,
                "output_tokens": 1,
                "cost_usd": 0.0,
            },
            korean.CACHE_PATH,
        )

    text = korean.report()

    assert "4 comments, 4 judged by Jev" in text
    assert "| hate against a group | 100.0%" in text
    abuse = next(line for line in text.splitlines() if line.startswith("| abuse, no group"))
    assert abuse.split("|")[2].strip().startswith("100.0%")  # 0.4 reaches the default
    assert abuse.split("|")[3].strip().startswith("0.0%")  # but not 0.5
    assert "| 종교 | - |" in text
    assert "not yet judged: 0" in text
    assert len(load_cache(path=korean.CACHE_PATH)) == 4


def test_dry_run_sends_nothing_and_writes_nothing(raw, capsys) -> None:
    assert korean.main(["collect", "--dry-run"]) == 0

    assert "4 of 4 answers to judge" in capsys.readouterr().out
    assert not korean.CACHE_PATH.exists()


def test_missing_data_says_where_to_put_it(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(korean, "RAW", tmp_path / "absent.tsv")

    with pytest.raises(SystemExit, match="absent.tsv is missing"):
        korean.draw()
