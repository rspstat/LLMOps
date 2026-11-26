"""A saved binary text classifier: its description and how it scores text.

The weights are stored with `save_pretrained` (safetensors, no pickle). `classifier.json` next
to them says what the model decides and how it was made.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

INFO_FILE = "classifier.json"
_INSTALL_HINT = "the classifier needs the train dependency group: `uv sync --group train`"


@dataclass(frozen=True)
class ClassifierInfo:
    task: str  # "guard" or "router"
    positive_label: str  # what a high score means: "attack" or "easy"
    threshold: float
    max_length: int  # tokens per window
    windows: int  # long texts are scored in up to this many windows; the highest score counts
    base_model: str
    base_revision: str
    trained_on: dict[str, Any] = field(default_factory=dict)
    created: str = ""


def write_info(directory: str | Path, info: ClassifierInfo) -> None:
    text = json.dumps(asdict(info), ensure_ascii=False, indent=2) + "\n"
    (Path(directory) / INFO_FILE).write_text(text, encoding="utf-8")


def read_info(directory: str | Path) -> ClassifierInfo:
    path = Path(directory) / INFO_FILE
    if not path.is_file():
        raise FileNotFoundError(f"no classifier at {directory} (missing {INFO_FILE})")
    return ClassifierInfo(**json.loads(path.read_text(encoding="utf-8")))


def load_ml():
    """torch and transformers, imported only when a classifier is actually used."""
    try:
        import torch
        import transformers
    except ImportError as exc:
        raise ImportError(_INSTALL_HINT) from exc
    return torch, transformers


def load_classifier(directory: str | Path):
    """The saved model in `directory`, whichever kind it is; both have `predict(texts)`."""
    if read_info(directory).base_model.startswith("tfidf"):
        from classifiers.training import Tfidf

        return Tfidf.load(directory)  # joblib: only load models you trained yourself
    return TextClassifier(directory)


class TextClassifier:
    """Scores texts with a fine-tuned model from a local directory (nothing is downloaded)."""

    def __init__(self, directory: str | Path, device: str | None = None) -> None:
        self.info = read_info(directory)
        torch, transformers = load_ml()
        self._torch = torch
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.tokenizer = transformers.AutoTokenizer.from_pretrained(
            str(directory), local_files_only=True
        )
        self.model = transformers.AutoModelForSequenceClassification.from_pretrained(
            str(directory), local_files_only=True
        )
        self.model.to(self.device).eval()

    def predict(self, texts: Sequence[str], batch_size: int = 32) -> list[float]:
        """Probability of the positive label for each text (max over its windows)."""
        return predict_scores(
            self.model,
            self.tokenizer,
            texts,
            max_length=self.info.max_length,
            windows=self.info.windows,
            device=self.device,
            batch_size=batch_size,
        )


def predict_scores(
    model,
    tokenizer,
    texts: Sequence[str],
    *,
    max_length: int,
    windows: int,
    device: str,
    batch_size: int = 32,
) -> list[float]:
    torch, _ = load_ml()
    if not texts:
        return []
    chunks: list[list[int]] = []
    owner: list[int] = []
    for index, text in enumerate(texts):
        encoded = tokenizer(
            text,
            truncation=True,
            max_length=max_length,
            stride=max_length // 4,
            return_overflowing_tokens=windows > 1,
        )
        ids = encoded["input_ids"]
        pieces = ids if windows > 1 else [ids]
        for piece in pieces[:windows]:
            chunks.append(piece)
            owner.append(index)

    scores = [0.0] * len(texts)
    model.eval()
    with torch.inference_mode():
        for start in range(0, len(chunks), batch_size):
            batch = tokenizer.pad(
                {"input_ids": chunks[start : start + batch_size]}, return_tensors="pt"
            ).to(device)
            probabilities = model(**batch).logits.softmax(dim=-1)[:, 1].tolist()
            for offset, p in enumerate(probabilities):
                index = owner[start + offset]
                scores[index] = max(scores[index], p)
    return scores
