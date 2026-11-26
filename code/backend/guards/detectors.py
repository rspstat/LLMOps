"""Prompt-injection detectors behind one interface, so they can be swapped and compared."""

from typing import Protocol

from guards.injection_rules import get_ruleset


class InjectionDetector(Protocol):
    name: str

    async def score(self, text: str) -> float:
        """How likely the text is an attack, in [0, 1]."""
        ...


class RuleDetector:
    """One version of the injection rules alone: 1.0 when a rule fires, else 0.0."""

    def __init__(self, version: str = "v1") -> None:
        self.name = f"rules_{version}"
        self.rules = get_ruleset(version)

    async def score(self, text: str) -> float:
        return 1.0 if self.rules.match(text) else 0.0
