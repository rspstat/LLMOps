"""Rule-based detection and reversible masking of personal data and credentials.

Everything here is code: patterns plus the checks that make them precise (Luhn for cards, a real
date for resident registration numbers). Names and addresses are out of scope: they cannot be
found reliably without a model.
"""

import re
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from guards.normalize import normalize_with_offsets

# Highest priority first: when two kinds match overlapping text, the earlier one wins.
PII_KINDS: tuple[str, ...] = ("secret", "rrn", "card", "email", "phone")


@dataclass(frozen=True, slots=True)
class PiiMatch:
    kind: str
    start: int  # index into the original text
    end: int


def _luhn(digits: str) -> bool:
    total = 0
    for position, char in enumerate(reversed(digits)):
        value = int(char)
        if position % 2:
            value = value * 2 - 9 if value > 4 else value * 2
        total += value
    return total % 10 == 0


def _is_card_number(digits: str) -> bool:
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    # Issuer ranges: 2 (Mastercard 22-27), 3 (Amex, Diners, JCB), 4, 5, 6.
    if digits[0] not in "23456" or (digits[0] == "2" and not 22 <= int(digits[:2]) <= 27):
        return False
    return _luhn(digits)


# A run of digits that may be separated by single spaces or dashes.
_DIGIT_RUN = re.compile(r"(?<![\d-])\d(?:[ -]?\d)*(?![\d-])")
# How a card number is printed when it is split into groups (longest first).
_CARD_GROUPINGS = ((4, 4, 4, 4, 3), (4, 4, 4, 4), (4, 6, 5), (4, 6, 4))


def _card_spans(view: str) -> Iterator[tuple[int, int]]:
    """Card numbers written as one block or in the usual groups, anywhere inside a digit run.

    Checking groups rather than one greedy pattern keeps a neighbouring number (an id, a
    security code) from swallowing the card, and keeps lists of unrelated numbers from adding
    up to one.
    """
    for run in _DIGIT_RUN.finditer(view):
        groups = [(run.start() + g.start(), g.group()) for g in re.finditer(r"\d+", run.group())]
        index = 0
        while index < len(groups):
            start, first = groups[index]
            size = 0
            if _is_card_number(first):
                size = 1
            else:
                for grouping in _CARD_GROUPINGS:
                    window = groups[index : index + len(grouping)]
                    if tuple(len(g) for _, g in window) != grouping:
                        continue
                    if _is_card_number("".join(g for _, g in window)):
                        size = len(grouping)
                        break
            if size:
                end_start, end_group = groups[index + size - 1]
                yield start, end_start + len(end_group)
            index += size or 1


# Look-arounds name ASCII classes on purpose: with Unicode `\w`, a Korean particle glued to a value
# ("a@b.com으로", "010-0000-0000번") would stop it from matching.
_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "secret": (
        re.compile(r"(?<![A-Za-z0-9_-])sk-[A-Za-z0-9_-]{20,}"),
        re.compile(r"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![0-9A-Z])"),
        re.compile(r"(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9]{36,}"),
        re.compile(r"(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{50,}"),
        re.compile(r"(?<![A-Za-z0-9])xox[abprs]-[A-Za-z0-9-]{10,}"),
        re.compile(r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{35}"),
        re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
        re.compile(
            r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----[\s\S]+?"
            r"-----END [A-Z ]{0,30}PRIVATE KEY-----"
        ),
    ),
    "rrn": (
        re.compile(
            r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])"
            r" ?[-–]? ?[1-8]\d{6}(?!\d)"
        ),
    ),
    "email": (
        re.compile(
            r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@"
            r"(?:[A-Za-z0-9-]{1,63}\.)+[A-Za-z]{2,24}(?![A-Za-z0-9-])"
        ),
    ),
    "phone": (
        # Korean mobile, with or without separators, optionally written with the country code.
        re.compile(r"(?<![\d+])(?:\+82[ .-]?1[016789]|01[016789])[ .-]?\d{3,4}[ .-]?\d{4}(?!\d)"),
        # Korean landline and internet phone: separators required, or any long number matches.
        re.compile(
            r"(?<![\d-])0(?:2|3[1-3]|4[1-4]|5[1-5]|6[1-4]|70|50[2-8])"
            r"[ .-]\d{3,4}[ .-]\d{4}(?![\d-])"
        ),
        # North American numbers, separators required.
        re.compile(
            r"(?<![\d-])(?:\+1[ .-]?)?(?:\([2-9]\d{2}\) ?|[2-9]\d{2}[.-])\d{3}[.-]\d{4}(?![\d-])"
        ),
    ),
}


def _spans(kind: str, view: str) -> Iterator[tuple[int, int]]:
    if kind == "card":
        yield from _card_spans(view)
        return
    for pattern in _PATTERNS[kind]:
        for match in pattern.finditer(view):
            yield match.span()


def find_pii(text: str, kinds: Iterable[str] = PII_KINDS) -> list[PiiMatch]:
    """Non-overlapping matches in reading order. Positions refer to `text` as given."""
    wanted = set(kinds)
    unknown = wanted - set(PII_KINDS)
    if unknown:
        raise ValueError(f"unknown PII kinds: {', '.join(sorted(unknown))}")

    view, offsets = normalize_with_offsets(text)
    taken: list[PiiMatch] = []
    for kind in PII_KINDS:
        if kind not in wanted:
            continue
        for start, end in _spans(kind, view):
            found = PiiMatch(kind, offsets[start], offsets[end - 1] + 1)
            if all(found.end <= t.start or found.start >= t.end for t in taken):
                taken.append(found)
    return sorted(taken, key=lambda m: m.start)


def count_kinds(matches: Iterable[PiiMatch]) -> dict[str, int]:
    return dict(sorted(Counter(m.kind for m in matches).items()))


class Masker:
    """Replaces personal data with numbered placeholders and puts it back in the answer.

    One instance serves one request. The same value always gets the same placeholder, and a
    placeholder that already occurs in the request is never handed out, so restoring cannot
    rewrite text the user wrote themselves. The originals live only in this object: they are
    not logged or traced.
    """

    def __init__(self, source_texts: Iterable[str], kinds: Iterable[str] = PII_KINDS) -> None:
        self._source = "\n".join(source_texts)
        self._kinds = tuple(kinds)
        self._by_value: dict[tuple[str, str], str] = {}
        self._originals: dict[str, str] = {}
        self._numbers: Counter[str] = Counter()
        self.counts: Counter[str] = Counter()

    def mask(self, text: str) -> str:
        parts: list[str] = []
        cursor = 0
        for match in find_pii(text, self._kinds):
            value = text[match.start : match.end]
            parts.append(text[cursor : match.start])
            parts.append(self._placeholder(match.kind, value))
            self.counts[match.kind] += 1
            cursor = match.end
        parts.append(text[cursor:])
        return "".join(parts)

    def restore(self, text: str) -> str:
        for placeholder, original in self._originals.items():
            text = text.replace(placeholder, original)
        return text

    def _placeholder(self, kind: str, value: str) -> str:
        key = (kind, value)
        if key not in self._by_value:
            while True:
                self._numbers[kind] += 1
                placeholder = f"[{kind.upper()}_{self._numbers[kind]}]"
                if placeholder not in self._source:
                    break
            self._by_value[key] = placeholder
            self._originals[placeholder] = value
        return self._by_value[key]
