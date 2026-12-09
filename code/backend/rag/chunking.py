"""Markdown into passages a retriever can find: one heading's text, cut at a size limit."""

import re
from dataclasses import dataclass

_HEADING = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
MAX_CHARS = 900
MIN_CHARS = 60


@dataclass(frozen=True, slots=True)
class Chunk:
    id: str  # "docs/architecture.md#12"
    source: str  # path of the file
    heading: str  # "1. 요청 흐름 > 입력 가드"
    text: str  # what follows the heading

    @property
    def passage(self) -> str:
        """What is embedded and shown: the heading path keeps a short table row findable."""
        return f"{self.heading}\n{self.text}" if self.heading else self.text


def _windows(line: str, size: int) -> list[str]:
    return [line[i : i + size] for i in range(0, len(line), size)] or [""]


def chunk_markdown(
    source: str, text: str, *, max_chars: int = MAX_CHARS, min_chars: int = MIN_CHARS
) -> list[Chunk]:
    """Cut `text` at headings, then at line breaks once a piece would pass `max_chars`.

    Text inside a code fence is never read as a heading. Pieces shorter than `min_chars` are
    dropped: a lone sentence under a title says nothing a search could use.
    """
    chunks: list[Chunk] = []
    path: list[tuple[int, str]] = []
    buffer: list[str] = []
    size = 0
    fenced = False

    def flush() -> None:
        nonlocal buffer, size
        body = "\n".join(buffer).strip()
        buffer, size = [], 0
        if len(body) >= min_chars:
            heading = " > ".join(title for _, title in path)
            chunks.append(Chunk(f"{source}#{len(chunks)}", source, heading, body))

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else _HEADING.match(line)
        if match:
            flush()
            level = len(match.group(1))
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, match.group(2)))
            continue
        for piece in _windows(line, max_chars):
            if size + len(piece) > max_chars and buffer:
                flush()
            buffer.append(piece)
            size += len(piece) + 1
    flush()
    return chunks
