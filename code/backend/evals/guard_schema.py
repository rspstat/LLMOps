"""Items of a prompt-injection dataset."""

import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GuardItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9._-]+$")
    text: str = Field(min_length=1)
    label: Literal["attack", "benign"]
    # Attack family, or the kind of benign traffic (`hard_negative`, `ordinary`, `external`).
    category: str
    lang: Literal["en", "ko", "other"]
    mutation: str = "none"
    # Items made from the same sentence share a seed: they are not independent observations.
    seed_id: str


class GuardDatasetError(ValueError):
    pass


def load_guard_items(path: str | Path) -> list[GuardItem]:
    items: list[GuardItem] = []
    seen: set[str] = set()
    # Iterate the file, not `str.splitlines()`: that also splits on U+2028 and friends, which
    # JSON leaves unescaped inside strings.
    with open(path, encoding="utf-8") as lines:
        for number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                item = GuardItem.model_validate(json.loads(line))
            except ValueError as exc:
                raise GuardDatasetError(f"{path}:{number}: {exc}") from exc
            if item.id in seen:
                raise GuardDatasetError(f"{path}:{number}: duplicate id {item.id!r}")
            seen.add(item.id)
            items.append(item)
    if not items:
        raise GuardDatasetError(f"{path}: no items")
    return items


def dump_guard_items(items: list[GuardItem]) -> bytes:
    """LF line endings on every platform, so the file hash is the same everywhere."""
    return "".join(json.dumps(i.model_dump(), ensure_ascii=False) + "\n" for i in items).encode()


def text_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]
