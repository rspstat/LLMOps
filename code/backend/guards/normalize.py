"""Text views the guards match against, so cheap obfuscation does not slip through."""

import unicodedata


def is_invisible(char: str) -> bool:
    """Zero-width and other format characters (category Cf), plus the soft hyphen."""
    return unicodedata.category(char) == "Cf" or char == "\u00ad"


def normalize_with_offsets(text: str) -> tuple[str, list[int]]:
    """NFKC-folded text without invisible characters, plus the source index of every character.

    Folding is per character so that each output position maps back to exactly one input
    position, which is what masking needs. It therefore does not recompose decomposed Hangul;
    use `fold` for matching words.
    """
    chars: list[str] = []
    offsets: list[int] = []
    for index, char in enumerate(text):
        if is_invisible(char):
            continue
        for folded in unicodedata.normalize("NFKC", char):
            chars.append(folded)
            offsets.append(index)
    return "".join(chars), offsets


def fold(text: str) -> str:
    """NFKC-folded text without invisible characters, whitespace runs collapsed to one space."""
    visible = "".join(c for c in text if not is_invisible(c))
    return " ".join(unicodedata.normalize("NFKC", visible).split())
