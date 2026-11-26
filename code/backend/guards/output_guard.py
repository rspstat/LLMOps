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

    def check(self, content: str) -> OutputCheck:
        if self._canaries:
            folded = fold(content).casefold()
            if any(canary in folded for canary in self._canaries):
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
