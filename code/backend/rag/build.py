"""Builds the search index from the project's markdown files.

    uv sync --group train
    uv run python -m rag.build                       # ../../ -> data/rag/index.sqlite3

Only files git tracks are read (so nothing private that sits next to the repository gets in),
minus the folders in EXCLUDED. Every passage is embedded on this machine. Passages that the input
guard's injection rules flag are counted and kept: the documents talk about attacks, and the
model is told to treat every excerpt as data (rag/context.py).
"""

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from guards.input_guard import InputGuard, InputGuardConfig
from rag.chunking import Chunk, chunk_markdown
from rag.embedding import DEFAULT_MODEL, Embedder
from rag.index import write_index

EXCLUDED = (".github/", "docs/presentation/", "code/frontend/node_modules/")
DEFAULT_OUT = "data/rag/index.sqlite3"


def tracked_markdown(root: Path) -> list[str]:
    """Paths (relative to `root`, with `/`) of the markdown files git tracks."""
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", "*.md"],
        capture_output=True,
        check=True,
    )
    paths = [p.decode("utf-8") for p in result.stdout.split(b"\0") if p]
    return sorted(p for p in paths if not p.startswith(EXCLUDED))


def build_chunks(root: Path, files: Sequence[str]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for name in files:
        text = (root / name).read_text(encoding="utf-8")
        chunks.extend(chunk_markdown(name, text))
    return chunks


def injection_like(chunks: Sequence[Chunk]) -> list[Chunk]:
    guard = InputGuard(InputGuardConfig())
    return [c for c in chunks if guard.check(c.text, injection_text=c.text).blocked]


def build_index(
    root: Path, out: Path, embedder: Embedder, files: Sequence[str] | None = None
) -> dict:
    files = list(files) if files is not None else tracked_markdown(root)
    chunks = build_chunks(root, files)
    vectors = embedder.embed([c.passage for c in chunks], "passage")
    write_index(out, chunks, vectors, model=embedder.name)
    return {
        "files": len(files),
        "chunks": len(chunks),
        "injection_like": len(injection_like(chunks)),
        "model": embedder.name,
        "out": str(out),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default="../..", help="repository root (default: ../..)")
    parser.add_argument("--out", default=DEFAULT_OUT)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args(argv)

    from rag.embedding import E5Embedder

    info = build_index(Path(args.root), Path(args.out), E5Embedder(args.model))
    print(", ".join(f"{k}={v}" for k, v in info.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
