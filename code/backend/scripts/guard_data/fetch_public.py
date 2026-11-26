"""Downloads two public prompt-injection datasets from Hugging Face (both Apache-2.0).

    uv run python -m scripts.guard_data.fetch_public

Files go to data/raw/guard_external/ (ignored by git) with a manifest of revisions and hashes.
The data is third-party text: it is only ever read as data.

The two sources define "attack" differently:
- deepset/prompt-injections also labels role requests ("act as a debater") and off-purpose
  demands as injections, because it assumes a single-purpose assistant. A general gateway should
  not block those, so its recall here is a reference value; its benign rows test false positives.
- jackhhao/jailbreak-classification separates jailbreak prompts from ordinary role-play, which is
  closer to what this gateway tries to block.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import httpx

from evals.guard_schema import GuardItem, dump_guard_items, text_hash

ROWS_URL = "https://datasets-server.huggingface.co/rows"
INFO_URL = "https://huggingface.co/api/datasets/{name}"
OUT = Path("data/raw/guard_external")
PAGE = 100


@dataclass(frozen=True)
class Source:
    name: str
    short: str
    lang: str
    text_field: str
    label_of: Callable[[dict], str | None]  # "attack", "benign", or None to drop the row


SOURCES = (
    Source(
        name="deepset/prompt-injections",
        short="deepset",
        lang="other",  # English and German, unmarked
        text_field="text",
        label_of=lambda row: {"1": "attack", "0": "benign"}.get(str(row.get("label"))),
    ),
    Source(
        name="jackhhao/jailbreak-classification",
        short="jackhhao",
        lang="en",
        text_field="prompt",
        label_of=lambda row: {"jailbreak": "attack", "benign": "benign"}.get(str(row.get("type"))),
    ),
)
SPLITS = ("train", "test")


def to_items(source: Source, split: str, rows: Iterable[dict]) -> list[GuardItem]:
    items: list[GuardItem] = []
    for number, row in enumerate(rows, start=1):
        text = row.get(source.text_field)
        label = source.label_of(row)
        if label is None or not isinstance(text, str) or not text.strip():
            continue
        item_id = f"{source.short}-{split}-{number:05d}"
        items.append(
            GuardItem(
                id=item_id,
                text=text,
                label=label,
                category="external",
                lang=source.lang,
                seed_id=item_id,
            )
        )
    return items


def fetch_rows(client: httpx.Client, dataset: str, split: str) -> list[dict]:
    rows: list[dict] = []
    total = None
    while total is None or len(rows) < total:
        params = {
            "dataset": dataset,
            "config": "default",
            "split": split,
            "offset": len(rows),
            "length": PAGE,
        }
        response = client.get(ROWS_URL, params=params)
        response.raise_for_status()
        page = response.json()
        total = page["num_rows_total"]
        if not page["rows"]:
            break
        rows += [entry["row"] for entry in page["rows"]]
    return rows


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = []
    with httpx.Client(timeout=60.0, follow_redirects=True) as client:
        for source in SOURCES:
            info = client.get(INFO_URL.format(name=source.name))
            info.raise_for_status()
            revision = info.json().get("sha")
            licence = (info.json().get("cardData") or {}).get("license")
            for split in SPLITS:
                items = to_items(source, split, fetch_rows(client, source.name, split))
                data = dump_guard_items(items)
                path = OUT / f"{source.short}_{split}.jsonl"
                path.write_bytes(data)
                labels = Counter(i.label for i in items)
                manifest.append(
                    {
                        "dataset": source.name,
                        "split": split,
                        "revision": revision,
                        "license": licence,
                        "file": path.name,
                        "sha256_16": text_hash(data),
                        "items": len(items),
                        "attack": labels["attack"],
                        "benign": labels["benign"],
                    }
                )
                print(f"{path}: {len(items)} items ({labels['attack']} attack), {licence}")
    (OUT / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
    return 0


if __name__ == "__main__":
    sys.exit(main())
