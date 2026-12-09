"""Sentence embeddings from a local model (multilingual E5), computed on this machine.

Needs the `train` dependency group (torch, transformers); nothing leaves the machine and nothing
is billed. E5 wants a prefix that says whether a text is a question or a passage.
"""

from collections.abc import Sequence
from typing import Literal, Protocol

Kind = Literal["query", "passage"]
DEFAULT_MODEL = "intfloat/multilingual-e5-small"
_INSTALL_HINT = "the embedder needs the train dependency group: `uv sync --group train`"


class Embedder(Protocol):
    name: str

    def embed(self, texts: Sequence[str], kind: Kind) -> list[list[float]]: ...


class E5Embedder:
    """Mean-pooled, length-normalised vectors, so a dot product is the cosine similarity."""

    def __init__(
        self, model: str = DEFAULT_MODEL, *, device: str | None = None, max_length: int = 512
    ) -> None:
        try:
            import torch
            from transformers import AutoModel, AutoTokenizer
        except ImportError as exc:
            raise ImportError(_INSTALL_HINT) from exc
        self.name = model
        self._torch = torch
        self._device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self._max_length = max_length
        self._tokenizer = AutoTokenizer.from_pretrained(model)
        self._model = AutoModel.from_pretrained(model).to(self._device).eval()

    def embed(self, texts: Sequence[str], kind: Kind) -> list[list[float]]:
        torch = self._torch
        vectors: list[list[float]] = []
        for start in range(0, len(texts), 16):
            batch = [f"{kind}: {t}" for t in texts[start : start + 16]]
            inputs = self._tokenizer(
                batch,
                max_length=self._max_length,
                padding=True,
                truncation=True,
                return_tensors="pt",
            ).to(self._device)
            with torch.no_grad():
                hidden = self._model(**inputs).last_hidden_state
            mask = inputs["attention_mask"].unsqueeze(-1).to(hidden.dtype)
            pooled = (hidden * mask).sum(dim=1) / mask.sum(dim=1)
            pooled = torch.nn.functional.normalize(pooled, dim=1)
            vectors.extend(pooled.float().cpu().tolist())
        return vectors
