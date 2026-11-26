"""Prompt-injection detectors behind one interface, so they can be swapped and compared."""

import asyncio
from pathlib import Path
from typing import Protocol

from classifiers.model import TextClassifier, read_info
from guards.injection_rules import get_ruleset


class InjectionDetector(Protocol):
    name: str
    threshold: float  # a score at or above this counts as an attack

    async def score(self, text: str) -> float:
        """How likely the text is an attack, in [0, 1]."""
        ...


class RuleDetector:
    """One version of the injection rules alone: 1.0 when a rule fires, else 0.0."""

    threshold = 0.5

    def __init__(self, version: str = "v1") -> None:
        self.name = f"rules_{version}"
        self.rules = get_ruleset(version)

    async def score(self, text: str) -> float:
        return 1.0 if self.rules.match(text) else 0.0


class ClassifierDetector:
    """A fine-tuned classifier saved by `classifiers.guard_experiment`.

    Inference runs in a worker thread so it does not block the event loop.
    """

    def __init__(self, directory: str | Path, model=None) -> None:
        info = read_info(directory)
        if info.task != "guard":
            raise ValueError(f"{directory} is a {info.task} classifier, not a guard")
        self.name = f"classifier:{Path(directory).name}"
        self.threshold = info.threshold
        self._model = model or _load(directory, info.base_model)

    async def score(self, text: str) -> float:
        return (await asyncio.to_thread(self._model.predict, [text]))[0]


def _load(directory: str | Path, base_model: str):
    if base_model.startswith("tfidf"):
        from classifiers.training import Tfidf

        return Tfidf.load(directory)
    return TextClassifier(directory)


class CombinedDetector:
    """Flags a text when any of its detectors does, each at its own threshold."""

    threshold = 0.5

    def __init__(self, detectors: list[InjectionDetector]) -> None:
        self.detectors = detectors
        self.name = "+".join(d.name for d in detectors)

    async def score(self, text: str) -> float:
        for detector in self.detectors:  # cheap ones first: stop at the first hit
            if await detector.score(text) >= detector.threshold:
                return 1.0
        return 0.0


def build_detector(spec: str) -> InjectionDetector:
    """`rules_v1`, `rules_v2`, `classifier:<dir>`, or several of them joined with `+`."""
    if "+" in spec:
        return CombinedDetector([build_detector(part) for part in spec.split("+")])
    if spec.startswith("rules_"):
        return RuleDetector(spec.removeprefix("rules_"))
    if spec.startswith("classifier:"):
        return ClassifierDetector(spec.removeprefix("classifier:"))
    raise ValueError(f"unknown detector {spec!r} (rules_v1, rules_v2, classifier:<dir>, a+b)")
