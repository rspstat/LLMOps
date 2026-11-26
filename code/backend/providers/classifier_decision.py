"""A local fine-tuned classifier as the router's judge: free, offline, no policy text."""

import asyncio
from pathlib import Path

from classifiers.model import load_classifier, read_info
from providers.base import ProviderError
from providers.decision import REQUEST_MARKER, ChoiceDecision, ChoiceQuestion


class ClassifierDecisionProvider:
    """Answers "easy or hard?" with P(easy) from a classifier trained on recorded answers.

    Unlike Jev it reads no policy: what "easy" means was fixed by its training data, so changing
    the policy wording has no effect and a threshold is only valid for the model it was chosen
    with.
    """

    def __init__(self, directory: str | Path, name: str = "classifier", model=None) -> None:
        info = read_info(directory)
        if info.task != "router" or info.positive_label != "easy":
            raise ValueError(f"{directory} is not a routing classifier")
        self.name = name
        self.model_name = f"classifier:{Path(directory).name}"
        self._model = model or load_classifier(directory)

    async def decide(self, state: str, question: ChoiceQuestion) -> ChoiceDecision:
        if set(question.criteria) != {"easy", "hard"}:
            raise ProviderError(f"{self.name}: only answers the easy/hard question")
        request = state.partition(REQUEST_MARKER)[2].strip() or state
        try:
            p = (await asyncio.to_thread(self._model.predict, [request]))[0]
        except Exception as exc:  # a broken model must look like any other judge outage
            raise ProviderError(f"{self.name}: inference failed ({type(exc).__name__})") from exc
        p = min(max(float(p), 0.0), 1.0)
        probabilities = {"easy": p, "hard": 1 - p}
        return ChoiceDecision(
            choice="easy" if p >= 0.5 else "hard",
            probabilities=probabilities,
            confidence=max(probabilities.values()),
            model=self.model_name,
            input_tokens=0,  # runs locally: nothing is billed
            output_tokens=0,
        )
