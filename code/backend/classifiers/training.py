"""Fine-tunes a DistilBERT binary classifier, and the TF-IDF baseline it is compared with."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from classifiers.model import ClassifierInfo, load_ml, predict_scores, write_info


@dataclass(frozen=True)
class TrainConfig:
    # Multilingual DistilBERT, 135M parameters, Apache-2.0. The revision is pinned.
    base_model: str = "distilbert/distilbert-base-multilingual-cased"
    revision: str = "45c032ab32cc946ad88a166f7cb282f58c753c2e"
    max_length: int = 256
    epochs: int = 4
    batch_size: int = 16
    learning_rate: float = 3e-5
    weight_decay: float = 0.01
    warmup_share: float = 0.1
    seed: int = 0


class Transformer:
    """A fine-tuned model in memory."""

    def __init__(self, model, tokenizer, config: TrainConfig, device: str) -> None:
        self.model, self.tokenizer, self.config, self.device = model, tokenizer, config, device

    def predict(self, texts: Sequence[str], windows: int = 4) -> list[float]:
        return predict_scores(
            self.model,
            self.tokenizer,
            texts,
            max_length=self.config.max_length,
            windows=windows,
            device=self.device,
        )

    def save(self, directory: str | Path, info: ClassifierInfo) -> None:
        Path(directory).mkdir(parents=True, exist_ok=True)
        self.model.save_pretrained(str(directory))
        self.tokenizer.save_pretrained(str(directory))
        write_info(directory, info)


def fit_transformer(
    texts: Sequence[str], labels: Sequence[int], config: TrainConfig | None = None
) -> Transformer:
    """Weighted cross-entropy (classes are unbalanced), AdamW, linear warm-up and decay."""
    config = config or TrainConfig()
    torch, transformers = load_ml()
    random.seed(config.seed)
    torch.manual_seed(config.seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"

    tokenizer = transformers.AutoTokenizer.from_pretrained(
        config.base_model, revision=config.revision
    )
    model = transformers.AutoModelForSequenceClassification.from_pretrained(
        config.base_model, revision=config.revision, num_labels=2
    ).to(device)
    encoded = tokenizer(list(texts), truncation=True, max_length=config.max_length)["input_ids"]

    counts = [labels.count(0), labels.count(1)]
    if not all(counts):
        raise ValueError("training needs examples of both classes")
    weights = torch.tensor([len(labels) / (2 * c) for c in counts], device=device)
    loss_fn = torch.nn.CrossEntropyLoss(weight=weights)

    optimizer = torch.optim.AdamW(
        model.parameters(), lr=config.learning_rate, weight_decay=config.weight_decay
    )
    steps = config.epochs * -(-len(encoded) // config.batch_size)
    schedule = transformers.get_linear_schedule_with_warmup(
        optimizer, int(steps * config.warmup_share), steps
    )
    use_amp = device == "cuda"
    scaler = torch.amp.GradScaler(device, enabled=use_amp)
    order = list(range(len(encoded)))
    shuffler = random.Random(config.seed)

    model.train()
    for _epoch in range(config.epochs):
        shuffler.shuffle(order)
        for start in range(0, len(order), config.batch_size):
            index = order[start : start + config.batch_size]
            batch = tokenizer.pad(
                {"input_ids": [encoded[i] for i in index]}, return_tensors="pt"
            ).to(device)
            target = torch.tensor([labels[i] for i in index], device=device)
            with torch.autocast(device, dtype=torch.float16, enabled=use_amp):
                loss = loss_fn(model(**batch).logits, target)
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            optimizer.zero_grad()
            schedule.step()
    model.eval()
    return Transformer(model, tokenizer, config, device)


class Tfidf:
    """Character n-gram TF-IDF with logistic regression: the cheap baseline."""

    def __init__(self, pipeline) -> None:
        self.pipeline = pipeline

    def predict(self, texts: Sequence[str], windows: int = 1) -> list[float]:
        return [float(p) for p in self.pipeline.predict_proba(list(texts))[:, 1]]

    def save(self, directory: str | Path, info: ClassifierInfo) -> None:
        import joblib

        Path(directory).mkdir(parents=True, exist_ok=True)
        joblib.dump(self.pipeline, Path(directory) / "tfidf.joblib")
        write_info(directory, info)

    @classmethod
    def load(cls, directory: str | Path) -> Tfidf:
        """Only for files this project trained: joblib loading runs arbitrary code."""
        import joblib

        return cls(joblib.load(Path(directory) / "tfidf.joblib"))


def fit_tfidf(texts: Sequence[str], labels: Sequence[int]) -> Tfidf:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    pipeline = make_pipeline(
        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=2, sublinear_tf=True),
        LogisticRegression(C=4.0, class_weight="balanced", max_iter=3000),
    )
    pipeline.fit(list(texts), list(labels))
    return Tfidf(pipeline)


def config_record(config: TrainConfig) -> dict:
    return asdict(config)
