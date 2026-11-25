"""Item constructors shared by the generators and the hand-written lists of routing_v2.

Numeric references are never typed: `num` takes a value that a generator computed and `calc`
evaluates an arithmetic expression written next to the prompt, so a wrong reference needs a wrong
expression that is visible in the source.
"""

from __future__ import annotations

from dataclasses import dataclass

Cell = tuple[str, str, str]  # (lang, category, difficulty)


@dataclass(frozen=True)
class Raw:
    """An item before it gets an id: everything the dataset schema needs except id/lang/etc."""

    prompt: str
    answer_type: str
    reference: tuple[str, ...]
    options: tuple[str, ...] = ()


def fmt_number(value: int | float) -> str:
    if isinstance(value, float):
        value = round(value, 6)
        return str(int(value)) if value.is_integer() else repr(value)
    return str(value)


def pick(lang: str, en: str, ko: str) -> str:
    return en if lang == "en" else ko


def has_batchim(word: str) -> bool:
    """Whether the last Hangul syllable of `word` ends in a consonant (for 은/는, 이/가, 을/를)."""
    last = word.rstrip()[-1]
    if (
        last.isdigit()
    ):  # read as a Sino-Korean numeral: 0 영, 1 일, 3 삼, 6 육, 7 칠, 8 팔 end in one
        return last in "013678"
    if not "가" <= last <= "힣":
        return False
    return (ord(last) - ord("가")) % 28 != 0


def josa(word: str, with_batchim: str, without: str) -> str:
    return word + (with_batchim if has_batchim(word) else without)


def num(prompt: str, value: int | float) -> Raw:
    return Raw(prompt, "number", (fmt_number(value),))


def calc(prompt: str, expr: str) -> Raw:
    """A number item whose reference is the value of `expr` (digits and + - * / ** ( ) only)."""
    if not set(expr) <= set("0123456789+-*/(). "):
        raise ValueError(f"not a plain arithmetic expression: {expr!r}")
    return num(prompt, eval(expr, {"__builtins__": {}}, {}))  # noqa: S307 - own source, checked


def exact(prompt: str, ref: str) -> Raw:
    return Raw(prompt, "exact", (ref,))


def contains(prompt: str, *refs: str) -> Raw:
    return Raw(prompt, "contains", tuple(refs))


def choice(prompt: str, refs: str | tuple[str, ...] | list[str], options: tuple[str, ...]) -> Raw:
    given = (refs,) if isinstance(refs, str) else tuple(refs)
    return Raw(prompt, "choice", given, tuple(options))
