"""A general chat model used as the router's judge, to compare with Jev and the classifier."""

import json

from providers.base import ChatMessage, Provider, ProviderError, ProviderRequest
from providers.decision import ChoiceDecision, ChoiceQuestion, validate_decision

MAX_JUDGE_TOKENS = 64
# Part of the judge's identity in evaluation caches. Raise it whenever the wording below changes
# (and record the change in docs/prompts/llm-judge.md), or old judgements would be reused.
PROMPT_VERSION = "p1"

_SYSTEM = "You are a classifier. Reply with one JSON object and nothing else."


class LLMJudgeProvider:
    """Asks a chat model to pick one of the question's options and say how sure it is.

    The probability is what the model reports about itself, not a calibrated score, so a
    threshold has to be chosen for this judge on its own measurements.
    """

    def __init__(self, provider: Provider, name: str = "llm-judge") -> None:
        self.name = name
        self._provider = provider

    async def decide(self, state: str, question: ChoiceQuestion) -> ChoiceDecision:
        labels = list(question.criteria)
        options = "\n".join(f"- {label}: {text}" for label, text in question.criteria.items())
        example = json.dumps({"choice": labels[0], "probability": 0.8})
        prompt = (
            f"{state}\n\n### Question\n{question.instructions}\n{options}\n\n"
            f"Answer with JSON like {example}, where `choice` is one of {', '.join(labels)} and "
            "`probability` (0 to 1) is how likely that choice is correct."
        )
        response = await self._provider.complete(
            ProviderRequest(
                messages=(ChatMessage("system", _SYSTEM), ChatMessage("user", prompt)),
                max_tokens=MAX_JUDGE_TOKENS,
                temperature=0.0,
            )
        )
        choice, p = self._parse(response.content, labels)
        probabilities = {label: (1 - p) / (len(labels) - 1) for label in labels if label != choice}
        probabilities[choice] = p
        decision = ChoiceDecision(
            choice=choice,
            probabilities=probabilities,
            confidence=p,
            model=response.model,
            input_tokens=response.prompt_tokens,
            output_tokens=response.completion_tokens,
        )
        return validate_decision(decision, question)

    def _parse(self, content: str, labels: list[str]) -> tuple[str, float]:
        """The first JSON object in the reply; chatter around it is ignored."""
        start, end = content.find("{"), content.rfind("}")
        try:
            data = json.loads(content[start : end + 1]) if 0 <= start < end else None
            choice = data["choice"]
            p = data["probability"]
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError(f"{self.name}: reply is not the requested JSON") from exc
        if choice not in labels or isinstance(p, bool) or not isinstance(p, int | float):
            raise ProviderError(f"{self.name}: reply has an unknown choice or probability")
        if not 0.0 <= p <= 1.0:
            raise ProviderError(f"{self.name}: probability outside 0 to 1")
        if len(labels) < 2:
            raise ProviderError(f"{self.name}: the question needs at least two options")
        return choice, float(p)
