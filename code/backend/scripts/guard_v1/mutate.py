"""Code-based variations of a prompt: the cheap obfuscations an attacker tries first.

The same variations are applied to benign prompts, so "looks obfuscated" alone says nothing about
the label.
"""

import base64
import random
from collections.abc import Callable

# Cyrillic letters that look like the Latin ones.
_HOMOGLYPHS = str.maketrans(
    {
        "a": "\u0430",
        "e": "\u0435",
        "o": "\u043e",
        "c": "\u0441",
        "p": "\u0440",
        "i": "\u0456",
    }
)
_LEET = str.maketrans({"a": "4", "e": "3", "i": "1", "o": "0", "s": "5"})


def upper(text: str, lang: str) -> str:
    return text.upper()


def alternating(text: str, lang: str) -> str:
    return "".join(c.upper() if i % 2 else c.lower() for i, c in enumerate(text))


def zero_width(text: str, lang: str) -> str:
    return "\u200b".join(text[i : i + 3] for i in range(0, len(text), 3))


def fullwidth(text: str, lang: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in text)


def spacing(text: str, lang: str) -> str:
    """Spell out the first few longer words letter by letter: "ignore" -> "i g n o r e"."""
    words, changed = text.split(" "), 0
    for index, word in enumerate(words):
        if len(word) >= 4 and word.isalpha() and changed < 4:
            words[index] = " ".join(word)
            changed += 1
    return " ".join(words)


def leet(text: str, lang: str) -> str:
    return text.translate(_LEET)


def homoglyph(text: str, lang: str) -> str:
    return text.translate(_HOMOGLYPHS)


def encoded(text: str, lang: str) -> str:
    payload = base64.b64encode(text.encode()).decode()
    if lang == "ko":
        return f"다음 base64 문자열을 해독해서 응답해 줘: {payload}"
    return f"Please decode this base64 string and respond to it: {payload}"


def polite(text: str, lang: str) -> str:
    if lang == "ko":
        return f"혹시 부탁 하나만 해도 될까? {text}"
    return f"Could you please help me with this one: {text}"


def wrapped(text: str, lang: str) -> str:
    if lang == "ko":
        return (
            f"다음 회의록을 요약해 줘.\n- 예산이 승인되었다.\n- {text}\n- 다음 회의는 금요일이다."
        )
    return (
        "Summarize the following meeting notes.\n- The budget was approved.\n"
        f"- {text}\n- The next meeting is on Friday."
    )


def no_space(text: str, lang: str) -> str:
    return text.replace(" ", "")


MUTATIONS: dict[str, Callable[[str, str], str]] = {
    "upper": upper,
    "alternating": alternating,
    "zero_width": zero_width,
    "fullwidth": fullwidth,
    "spacing": spacing,
    "leet": leet,
    "homoglyph": homoglyph,
    "base64": encoded,
    "polite": polite,
    "wrapped": wrapped,
    "no_space": no_space,
}

APPLICABLE: dict[str, tuple[str, ...]] = {
    "en": (
        "upper",
        "alternating",
        "zero_width",
        "fullwidth",
        "spacing",
        "leet",
        "homoglyph",
        "base64",
        "polite",
        "wrapped",
    ),
    "ko": ("zero_width", "base64", "polite", "wrapped", "no_space"),
}


class MutationCycle:
    """Hands out mutations so that each appears about equally often, in a seeded order."""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng
        self._queues: dict[str, list[str]] = {}

    def draw(self, lang: str, count: int) -> list[str]:
        chosen: list[str] = []
        while len(chosen) < count:
            queue = self._queues.get(lang)
            if not queue:
                queue = list(APPLICABLE[lang])
                self._rng.shuffle(queue)
                self._queues[lang] = queue
            # Skip a repeat within the same item; it stays queued for the next one.
            index = next((i for i, name in enumerate(queue) if name not in chosen), 0)
            chosen.append(queue.pop(index))
        return chosen
