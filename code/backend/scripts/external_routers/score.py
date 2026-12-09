"""Score the routing datasets with two existing routers, to compare them with ours.

Run this in a SEPARATE environment: RouteLLM and LiteLLM are not dependencies of this project
(they pull in a lot, and the comparison only needs the numbers they produce).

    python -m venv .venv-external
    .venv-external/Scripts/pip install routellm litellm      # Windows; bin/pip elsewhere
    .venv-external/Scripts/python scripts/external_routers/score.py

It writes one score per prompt to `evals/external_scores/routing_v2.json`. Nothing is sent to any
model or API: RouteLLM's BERT router runs locally (its checkpoint is downloaded from Hugging Face)
and LiteLLM's complexity classifier is a local rule scorer. `compare.py` reads the file with the
cached model answers, so the comparison needs neither package.

Scores follow the convention of both tools: higher means "send to the stronger model".

  routellm_bert      RouteLLM `bert` router, `routellm/bert_gpt4_augmented`: the estimated chance
                     the strong model wins (trained on Chatbot Arena preference data).
  litellm_heuristic  LiteLLM `ComplexityRouter.classify()` weighted score with its default config.
  litellm_tier       the tier LiteLLM picked from that score (SIMPLE ... REASONING), kept for
                     reading; the comparison uses the score.

The `mf` and `sw_ranking` routers of RouteLLM need an OpenAI key for embeddings and `causal_llm`
needs an 8B model, so they are not run.
"""

import argparse
import hashlib
import importlib.metadata
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock

DATASETS = ("routing_v2_dev.jsonl", "routing_v2_holdout.jsonl")
BERT_CHECKPOINT = "routellm/bert_gpt4_augmented"
DEFAULT_OUT = Path("evals/external_scores/routing_v2.json")


def dataset_hash(path: Path) -> str:
    """Short hash of a dataset file that does not change with the checkout's line endings."""
    text = path.read_text(encoding="utf-8")  # universal newlines: CRLF and LF read the same
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read_prompts(directory: Path) -> dict[str, str]:
    prompts: dict[str, str] = {}
    for name in DATASETS:
        for line in (directory / name).read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                prompts[row["id"]] = row["prompt"]
    return prompts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--datasets", type=Path, default=Path("evals/datasets"))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    # RouteLLM creates an OpenAI client when it is imported, which fails without a key. The BERT
    # router never calls OpenAI, so a placeholder is enough (and no real key is read or needed).
    os.environ.setdefault("OPENAI_API_KEY", "placeholder-not-used-by-the-bert-router")
    from litellm.router_strategy.complexity_router.complexity_router import ComplexityRouter
    from routellm.routers.routers import BERTRouter

    prompts = read_prompts(args.datasets)
    bert = BERTRouter(BERT_CHECKPOINT, num_labels=3)
    complexity = ComplexityRouter("probe", ctx=MagicMock(), complexity_router_config=None)

    scores: dict[str, dict[str, float | str]] = {
        "routellm_bert": {},
        "litellm_heuristic": {},
        "litellm_tier": {},
    }
    for number, (item_id, prompt) in enumerate(prompts.items(), start=1):
        scores["routellm_bert"][item_id] = float(bert.calculate_strong_win_rate(prompt))
        tier, score, _ = complexity.classify(prompt)
        scores["litellm_heuristic"][item_id] = float(score)
        scores["litellm_tier"][item_id] = tier.value
        if number % 100 == 0:
            print(f"scored {number}/{len(prompts)}")

    meta = {
        "created": datetime.now(UTC).isoformat(timespec="seconds"),
        "items": len(prompts),
        "datasets": {name: dataset_hash(args.datasets / name) for name in DATASETS},
        "packages": {
            name: importlib.metadata.version(name) for name in ("routellm", "litellm", "torch")
        },
        "routellm_bert_checkpoint": BERT_CHECKPOINT,
        "litellm_config": "ComplexityRouterConfig defaults (classifier_type heuristic)",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"meta": meta, "scores": scores}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {args.out} ({len(prompts)} prompts)")


if __name__ == "__main__":
    main()
