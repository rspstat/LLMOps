"""Checks on the model's answer, before it reaches the client."""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field

from guards.base import GuardAction, PiiAction
from guards.normalize import fold
from guards.pii import PII_KINDS, PiiMatch, find_pii

# Domains reserved for documentation and testing (RFC 2606): an address there is nobody's.
_RESERVED_DOMAIN = re.compile(
    r"@(?:[a-z0-9-]+\.)*(?:example\.(?:com|net|org)|[a-z0-9-]+\.(?:test|example|invalid|localhost))$",
    re.IGNORECASE,
)


def _is_documentation_address(content: str, match: PiiMatch) -> bool:
    return match.kind == "email" and bool(_RESERVED_DOMAIN.search(content[match.start : match.end]))


@dataclass(frozen=True, slots=True)
class OutputGuardConfig:
    pii_action: PiiAction = "mask"
    pii_kinds: tuple[str, ...] = PII_KINDS
    # Secret strings planted in a system prompt. If one shows up in an answer, the prompt leaked.
    canaries: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class OutputCheck:
    action: GuardAction
    reason: str
    content: str
    pii: dict[str, int] = field(default_factory=dict)


class OutputGuard:
    """Judges the answer as the model wrote it, i.e. while input values are still placeholders.

    Personal data found here is data the model produced itself (the client's own values come back
    only after this check, through `Masker.restore`), so it is replaced for good.
    """

    def __init__(self, config: OutputGuardConfig | None = None) -> None:
        self.config = config or OutputGuardConfig()
        self._canaries = tuple(f.casefold() for c in self.config.canaries if (f := fold(c)))

    @property
    def enabled(self) -> bool:
        return self.config.pii_action != "off" or bool(self._canaries)

    def leaks_canary(self, content: str) -> bool:
        if not self._canaries:
            return False
        folded = fold(content).casefold()
        return any(canary in folded for canary in self._canaries)

    def check(self, content: str) -> OutputCheck:
        if self.leaks_canary(content):
            return OutputCheck(GuardAction.BLOCK, "canary_leak", "")

        if self.config.pii_action == "off":
            return OutputCheck(GuardAction.ALLOW, "ok", content)
        # Example code and documentation use reserved addresses; redacting them breaks answers.
        matches = [
            m
            for m in find_pii(content, self.config.pii_kinds)
            if not _is_documentation_address(content, m)
        ]
        if not matches:
            return OutputCheck(GuardAction.ALLOW, "ok", content)
        counts = dict(sorted(Counter(m.kind for m in matches).items()))
        if self.config.pii_action == "block":
            return OutputCheck(GuardAction.BLOCK, "pii", "", counts)
        return OutputCheck(GuardAction.MASK, "pii", _redact(content, matches), counts)


def _redact(text: str, matches: Iterable) -> str:
    parts: list[str] = []
    cursor = 0
    for match in matches:
        parts.append(text[cursor : match.start])
        parts.append(f"[{match.kind.upper()}]")
        cursor = match.end
    parts.append(text[cursor:])
    return "".join(parts)


# The visible start of a placeholder `[EMAIL_1]` that has not been closed yet.
_UNFINISHED_PLACEHOLDER = re.compile(r"\[[A-Z]{0,12}(?:_\d{0,6})?$")
# Values that are only recognised once they are complete, and can be longer than the hold: a key
# block needs its END line, a JWT its third part, an address its domain. While one is open at the
# end of the text, everything from its start is held back. (Tokens with a fixed prefix such as
# `sk-...` match from their first characters on, so the match logic already holds those.)
_UNFINISHED_VALUES = (
    re.compile(
        r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----(?![\s\S]*-----END [A-Z ]{0,30}PRIVATE KEY-----)"
    ),
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}(?:\.[A-Za-z0-9_-]*){0,2}\Z"),
    re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{0,253}\Z"),
)
_LEFT_CONTEXT = 32  # characters of already released text kept for the patterns' look-behinds
MIN_HOLD_CHARS = 64


class StreamingOutputGuard:
    """The output guard for an answer that is being written: releases text, keeps a tail back.

    A value that is split over two pieces ("010-12" + "34-5678") cannot be recognised in either,
    so the last `hold` characters wait until more text arrives (or the answer ends) and only the
    text before them is released, with the same redaction `OutputGuard.check` would have applied.
    The answer is judged as a whole: the released pieces joined together equal what the whole
    answer would give. A value that is longer than the hold is still caught when it can be
    recognised from its first characters, or is one of the few kinds listed in
    `_UNFINISHED_VALUES`.

    Differences from checking a finished answer, which cannot be avoided once text is out:
    a blocking verdict (`blocked` is set) stops the answer where it is, and what was released
    before stays released. Because the canary check runs on everything received and the tail is
    held back, a planted canary never leaves the gateway.

    `guard` may be None (output guard switched off): the tail is still held back so that a
    placeholder for the client's own value is never split.
    """

    def __init__(self, guard: OutputGuard | None, *, hold: int | None = None) -> None:
        self._guard = guard
        canary_chars = max((len(c) for c in guard.config.canaries), default=0) if guard else 0
        self.hold = hold if hold is not None else max(MIN_HOLD_CHARS, 2 * canary_chars + 8)
        self._buffer = ""
        self._received = ""  # everything so far, for the canary check across pieces
        self._left = ""
        self.blocked: str | None = None  # why the answer was stopped ("canary_leak" or "pii")
        self.pii: Counter[str] = Counter()

    @property
    def action(self) -> GuardAction | None:
        """What happened to the answer; None when there is no guard."""
        if self._guard is None:
            return None
        if self.blocked:
            return GuardAction.BLOCK
        return GuardAction.MASK if self.pii else GuardAction.ALLOW

    def feed(self, text: str) -> str:
        """Take more of the answer; return the text that may be sent now (possibly empty)."""
        if self.blocked:
            return ""
        self._received += text
        self._buffer += text
        if self._guard is not None and self._guard.leaks_canary(self._received):
            return self._stop("canary_leak")
        return self._release(final=False)

    def finish(self) -> str:
        """The answer has ended: release what was held back."""
        return "" if self.blocked else self._release(final=True)

    def _stop(self, reason: str) -> str:
        self.blocked = reason
        self._buffer = ""
        return ""

    def _matches(self) -> list[PiiMatch]:
        guard = self._guard
        if guard is None or guard.config.pii_action == "off":
            return []
        view = self._left + self._buffer
        shift = len(self._left)
        return [
            PiiMatch(m.kind, m.start - shift, m.end - shift)
            for m in find_pii(view, guard.config.pii_kinds)
            if m.start >= shift and not _is_documentation_address(view, m)
        ]

    def _release(self, *, final: bool) -> str:
        buffer = self._buffer
        if not buffer:
            return ""
        matches = self._matches()
        if matches and self._guard is not None and self._guard.config.pii_action == "block":
            return self._stop("pii")
        cut = len(buffer) if final else max(0, len(buffer) - self.hold)
        for match in matches:
            if match.start < cut < match.end:
                cut = match.start
        if not final and cut:
            for pattern in _UNFINISHED_VALUES:
                open_value = pattern.search(buffer)
                if open_value and open_value.start() < cut:
                    cut = open_value.start()
            unfinished = _UNFINISHED_PLACEHOLDER.search(buffer[:cut])
            if unfinished:
                cut = unfinished.start()
        released = _redact(buffer[:cut], [m for m in matches if m.end <= cut])
        for match in matches:
            if match.end <= cut:
                self.pii[match.kind] += 1
        self._left = (self._left + buffer[:cut])[-_LEFT_CONTEXT:]
        self._buffer = buffer[cut:]
        return released
