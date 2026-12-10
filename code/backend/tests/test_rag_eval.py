import json
from dataclasses import asdict

import pytest

from evals import rag_eval
from evals.rag_eval import Question, choose_threshold, contains_any, rate


def q(qid, split, in_scope, any_of=("x",)):
    return Question(qid, "?", list(any_of), "a.md" if in_scope else None, in_scope, split)


def top(score, has_answer=False, source="a.md"):
    return [{"chunk": "c", "source": source, "score": score, "has_answer": has_answer}]


def test_contains_any_ignores_case_and_needs_one_word():
    assert contains_any("The Retry-After header", ["retry-after"])
    assert contains_any("nothing", ["a", "nothing"])
    assert not contains_any("nothing", ["something"])


def test_rate_is_dash_without_data_and_has_an_interval():
    assert rate([]) == "-"
    assert rate([True, False]).startswith("50% (")


def test_threshold_separates_dev_scores_and_ignores_holdout():
    questions = [
        q("i1", "dev", True),
        q("i2", "dev", True),
        q("o1", "dev", False),
        q("o2", "dev", False),
        q("h1", "holdout", True),
        q("h2", "holdout", False),
    ]
    scores = {"i1": 0.9, "i2": 0.85, "o1": 0.7, "o2": 0.75, "h1": 0.1, "h2": 0.99}
    retrieval = {k: top(v) for k, v in scores.items()}
    assert choose_threshold(questions, retrieval) == 0.85
    # holdout scores move without changing the cut
    retrieval["h1"], retrieval["h2"] = top(0.99), top(0.0)
    assert choose_threshold(questions, retrieval) == 0.85


def test_threshold_takes_the_lowest_cut_on_a_tie():
    questions = [
        q("i1", "dev", True),
        q("i2", "dev", True),
        q("o1", "dev", False),
        q("o2", "dev", False),
    ]
    scores = {"i1": 0.8, "i2": 0.9, "o1": 0.4, "o2": 0.85}
    # cuts 0.8 and 0.9 both reach a balanced accuracy of 0.75; the lower one wins
    assert choose_threshold(questions, {k: top(v) for k, v in scores.items()}) == 0.8


@pytest.fixture
def caches(tmp_path, monkeypatch):
    questions = tmp_path / "q.jsonl"
    rows = [
        q("i1", "dev", True, ["alpha"]),
        q("i2", "holdout", True, ["beta"]),
        q("o1", "dev", False),
        q("o2", "holdout", False),
    ]
    questions.write_text("\n".join(json.dumps(asdict(r)) for r in rows), encoding="utf-8")
    retrieval = tmp_path / "r.json"
    retrieval.write_text(
        json.dumps(
            {
                "i1": top(0.9, True),
                "i2": top(0.85, False),
                "o1": top(0.5),
                "o2": top(0.6),
            }
        ),
        encoding="utf-8",
    )
    answers = tmp_path / "a.jsonl"
    answers.write_text(
        "\n".join(
            json.dumps(r)
            for r in [
                {"id": "i1", "condition": "plain", "answer": "no idea", "prompt_tokens": 10},
                {"id": "i1", "condition": "rag2", "answer": "it is ALPHA", "prompt_tokens": 500},
                {"id": "i2", "condition": "plain", "answer": "beta?", "prompt_tokens": 10},
                {
                    "id": "i2",
                    "condition": "rag2",
                    "answer": "not in the docs",
                    "prompt_tokens": 400,
                },
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(rag_eval, "QUESTIONS", questions)
    monkeypatch.setattr(rag_eval, "RETRIEVAL_CACHE", retrieval)
    monkeypatch.setattr(rag_eval, "ANSWER_CACHE", answers)
    return tmp_path


def test_report_counts_fixed_and_broken_answers(caches):
    text = rag_eval.report()
    # dev: i1 is fixed by the passages; holdout: i2 is broken by them
    assert "| dev | 1 | 0% " in text and "| 1 | 0 |" in text
    assert "| holdout | 1 | 100% " in text and "| 0 | 1 |" in text
    assert "found 100% (" in text and "not found 0% (" in text
    assert "prompt tokens per question: 10 without, 450 with passages" in text


def test_report_without_answers_still_reports_retrieval(caches, monkeypatch, tmp_path):
    monkeypatch.setattr(rag_eval, "ANSWER_CACHE", tmp_path / "missing.jsonl")
    text = rag_eval.report()
    assert "hit@1" in text and "Does the small model" not in text


def test_answers_refuse_without_the_live_switch(monkeypatch, capsys):
    monkeypatch.delenv("ALLOW_LIVE_CALLS", raising=False)
    assert rag_eval.main(["answers"]) == rag_eval.EXIT_REFUSED
    assert "ALLOW_LIVE_CALLS" in capsys.readouterr().err
