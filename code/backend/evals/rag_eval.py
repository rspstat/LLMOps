"""Measures document search (rag/) and what it does for the small model's answers.

    uv run --group train python -m evals.rag_eval retrieve                 # embeds locally, no cost
    ALLOW_LIVE_CALLS=1 uv run python -m evals.rag_eval answers             # small model, ~70 calls
    uv run python -m evals.rag_eval report                                  # replays both caches

Questions (evals/datasets/rag_questions_v1.jsonl): 35 about this project's own documents, each
with the words a correct answer must contain (checked to occur in the named file), and 12 that the
documents cannot answer. Even-numbered questions are the development half, the others the holdout
half. The score threshold is chosen on the development half only, the one that gets the most of
the in-scope questions accepted and the out-of-scope ones rejected (balanced accuracy of the best
passage's score), and the holdout half is read once.

An answer counts as correct when it contains one of the words (case ignored). That is a coarse
check: it cannot tell a right answer from a wrong one that repeats the word, and it misses a
right answer worded differently.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from evals.metrics import wilson_interval
from rag.context import with_context
from rag.index import Hit, Index

QUESTIONS = Path("evals/datasets/rag_questions_v1.jsonl")
INDEX_PATH = Path("data/rag/index.sqlite3")
RETRIEVAL_CACHE = Path("evals/cache/rag-retrieval-v1.json")
ANSWER_CACHE = Path("evals/cache/rag-answers-v1.jsonl")
TOP_K = 3
SHOWN = 5
MAX_TOKENS = 300
EXIT_OK, EXIT_FAIL, EXIT_REFUSED = 0, 1, 2
# The answer condition for the gateway's current framing (rag/context.py). The cache also keeps
# `rag`, the answers with the first framing (everything in one system message).
CURRENT = "rag2"


@dataclass(frozen=True, slots=True)
class Question:
    id: str
    question: str
    any_of: list[str]
    source: str | None
    in_scope: bool
    split: str


def load_questions() -> list[Question]:
    return [
        Question(**json.loads(line))
        for line in QUESTIONS.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def contains_any(text: str, words: list[str]) -> bool:
    folded = text.casefold()
    return any(w.casefold() in folded for w in words)


# retrieval


def retrieve() -> int:
    from rag.embedding import E5Embedder

    index = Index(INDEX_PATH)
    embedder = E5Embedder(index.model)
    questions = load_questions()
    vectors = embedder.embed([q.question for q in questions], "query")
    results = {}
    for question, vector in zip(questions, vectors, strict=True):
        hits = index.search(vector, SHOWN)
        results[question.id] = [
            {
                "chunk": h.chunk.id,
                "source": h.chunk.source,
                "score": h.score,
                "has_answer": contains_any(h.chunk.passage, question.any_of),
            }
            for h in hits
        ]
    RETRIEVAL_CACHE.parent.mkdir(parents=True, exist_ok=True)
    RETRIEVAL_CACHE.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(questions)} questions, {len(index)} passages -> {RETRIEVAL_CACHE}")
    return EXIT_OK


def load_retrieval() -> dict[str, list[dict]]:
    if not RETRIEVAL_CACHE.exists():
        raise SystemExit("run `retrieve` first")
    return json.loads(RETRIEVAL_CACHE.read_text(encoding="utf-8"))


def choose_threshold(questions: list[Question], retrieval: dict[str, list[dict]]) -> float:
    """The score cut that best separates the development questions the documents can answer from
    those they cannot (balanced accuracy of the best passage's score); the lowest on a tie."""
    dev = [q for q in questions if q.split == "dev"]
    inside = [retrieval[q.id][0]["score"] for q in dev if q.in_scope]
    outside = [retrieval[q.id][0]["score"] for q in dev if not q.in_scope]
    candidates = sorted({round(s, 4) for s in inside + outside})
    best, best_value = 0.0, -1.0
    for cut in candidates:
        accepted = sum(s >= cut for s in inside) / len(inside)
        rejected = sum(s < cut for s in outside) / len(outside)
        value = (accepted + rejected) / 2
        if value > best_value + 1e-12:
            best, best_value = cut, value
    return best


# answers


def hits_for(question: Question, retrieval, chunks: dict[str, object], cut: float) -> list[Hit]:
    return [
        Hit(chunks[r["chunk"]], r["score"])
        for r in retrieval[question.id][:TOP_K]
        if r["score"] >= cut
    ]


async def make_answers() -> int:
    from gateway.settings import Settings
    from gateway.wiring import build_registry
    from providers.base import ChatMessage, ProviderError, ProviderRequest

    if os.environ.get("ALLOW_LIVE_CALLS") != "1":
        print("Refusing to call the small model: set ALLOW_LIVE_CALLS=1.", file=sys.stderr)
        return EXIT_REFUSED
    settings = Settings()
    if settings.small_provider == "mock":
        print("SMALL_PROVIDER is mock: these answers would say nothing.", file=sys.stderr)
        return EXIT_REFUSED
    provider = build_registry(settings).routes["small"]
    questions = [q for q in load_questions() if q.in_scope]
    retrieval = load_retrieval()
    cut = choose_threshold(load_questions(), retrieval)
    chunks = {c.id: c for c in Index(INDEX_PATH).chunks}

    ANSWER_CACHE.parent.mkdir(parents=True, exist_ok=True)
    done = set()
    if ANSWER_CACHE.exists():
        done = {
            (r["id"], r["condition"])
            for r in map(json.loads, ANSWER_CACHE.read_text(encoding="utf-8").splitlines())
            if not r.get("error")
        }
    failures = 0
    with open(ANSWER_CACHE, "a", encoding="utf-8", newline="\n") as out:
        for q in questions:
            hits = hits_for(q, retrieval, chunks, cut)
            for condition, messages in (
                ("plain", [ChatMessage("user", q.question)]),
                (
                    CURRENT,
                    with_context([ChatMessage("user", q.question)], hits)
                    if hits
                    else [ChatMessage("user", q.question)],
                ),
            ):
                if (q.id, condition) in done:
                    continue
                try:
                    response = await provider.complete(
                        ProviderRequest(tuple(messages), MAX_TOKENS, 0.0)
                    )
                    record = {
                        "id": q.id,
                        "condition": condition,
                        "passages": len(hits) if condition == CURRENT else 0,
                        "answer": response.content,
                        "model": response.model,
                        "prompt_tokens": response.prompt_tokens,
                        "completion_tokens": response.completion_tokens,
                    }
                except ProviderError as exc:
                    failures += 1
                    record = {"id": q.id, "condition": condition, "error": str(exc)[:200]}
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                out.flush()
    print(f"threshold {cut}; done, {failures} failed calls (run again to retry them)")
    return EXIT_OK if not failures else EXIT_FAIL


# report


def rate(flags: list[bool]) -> str:
    if not flags:
        return "-"
    low, high = wilson_interval(sum(flags), len(flags))
    return f"{sum(flags) / len(flags):.0%} ({low:.0%}~{high:.0%}) {sum(flags)}/{len(flags)}"


def report() -> str:
    questions = load_questions()
    retrieval = load_retrieval()
    cut = choose_threshold(questions, retrieval)
    lines = [f"{len(questions)} questions; score threshold chosen on dev: {cut}", ""]

    def first_rank(q: Question) -> int | None:
        for rank, r in enumerate(retrieval[q.id], start=1):
            if r["has_answer"]:
                return rank
        return None

    lines += [
        "### Does the search find the passage with the answer? (in-scope questions)",
        "",
        "| half | n | hit@1 | hit@3 | hit@5 | MRR@5 | right file in top 3 |",
        "|---|---|---|---|---|---|---|",
    ]
    for split in ("dev", "holdout"):
        group = [q for q in questions if q.split == split and q.in_scope]
        ranks = [first_rank(q) for q in group]
        mrr = sum(1 / r for r in ranks if r) / len(group)
        right_file = [any(r["source"] == q.source for r in retrieval[q.id][:3]) for q in group]
        lines.append(
            f"| {split} | {len(group)} | "
            + " | ".join(rate([bool(r and r <= k) for r in ranks]) for k in (1, 3, 5))
            + f" | {mrr:.2f} | {rate(right_file)} |"
        )

    lines += [
        "",
        f"### Which questions get passages at all? (best score >= {cut})",
        "",
        "| half | in-scope accepted | out-of-scope rejected |",
        "|---|---|---|",
    ]
    for split in ("dev", "holdout"):
        inside = [q for q in questions if q.split == split and q.in_scope]
        outside = [q for q in questions if q.split == split and not q.in_scope]
        lines.append(
            f"| {split} | {rate([retrieval[q.id][0]['score'] >= cut for q in inside])} | "
            f"{rate([retrieval[q.id][0]['score'] < cut for q in outside])} |"
        )
    best_in = [retrieval[q.id][0]["score"] for q in questions if q.in_scope]
    best_out = [retrieval[q.id][0]["score"] for q in questions if not q.in_scope]
    lines.append(
        f"\nbest-passage score: in-scope {min(best_in):.3f}~{max(best_in):.3f}, "
        f"out-of-scope {min(best_out):.3f}~{max(best_out):.3f}"
    )

    if ANSWER_CACHE.exists():
        answers: dict[tuple[str, str], dict] = {}
        for line in ANSWER_CACHE.read_text(encoding="utf-8").splitlines():
            record = json.loads(line)
            answers[(record["id"], record["condition"])] = record
        lines += [
            "",
            "### Does the small model answer better with the passages? (in-scope, keyword check)",
            "",
            "| half | n | without passages | with passages (first framing) | with passages "
            "| fixed | broken |",
            "|---|---|---|---|---|---|---|",
        ]

        def correct(q: Question, condition: str) -> bool | None:
            record = answers.get((q.id, condition))
            if not record or "answer" not in record:
                return None
            return contains_any(record["answer"], q.any_of)

        for split in ("dev", "holdout"):
            group = [q for q in questions if q.split == split and q.in_scope]
            scored = [(correct(q, "plain"), correct(q, CURRENT), correct(q, "rag")) for q in group]
            scored = [s for s in scored if s[0] is not None and s[1] is not None]
            lines.append(
                f"| {split} | {len(scored)} | {rate([a for a, _, _ in scored])} "
                f"| {rate([old for _, _, old in scored if old is not None])} "
                f"| {rate([b for _, b, _ in scored])} "
                f"| {sum(b and not a for a, b, _ in scored)} "
                f"| {sum(a and not b for a, b, _ in scored)} |"
            )
        by_retrieval: dict[bool, list[bool]] = {True: [], False: []}
        for q in questions:
            if q.in_scope and correct(q, CURRENT) is not None:
                found = any(r["has_answer"] for r in retrieval[q.id][:TOP_K])
                by_retrieval[found].append(correct(q, CURRENT))
        lines += [
            "",
            "with passages, by whether the top 3 held a passage with the answer: "
            f"found {rate(by_retrieval[True])}; not found {rate(by_retrieval[False])}",
        ]
        tokens = [
            r["prompt_tokens"] for (i, c), r in answers.items() if c == CURRENT and "answer" in r
        ]
        base = [
            r["prompt_tokens"] for (i, c), r in answers.items() if c == "plain" and "answer" in r
        ]
        if tokens and base:
            lines.append(
                f"\nprompt tokens per question: {sum(base) / len(base):.0f} without, "
                f"{sum(tokens) / len(tokens):.0f} with passages"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=["retrieve", "answers", "report"])
    args = parser.parse_args(argv)
    if args.command == "retrieve":
        return retrieve()
    if args.command == "answers":
        return asyncio.run(make_answers())
    print(report())
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
