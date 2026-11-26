from dataclasses import dataclass

from guards.base import GuardAction, GuardResult, PiiAction
from guards.injection_rules import get_ruleset
from guards.pii import PII_KINDS, find_pii


@dataclass(frozen=True, slots=True)
class InputGuardConfig:
    max_input_chars: int = 8000
    block_injection: bool = True
    rules_version: str = "v2"  # guards/injection_rules.py; versions are never edited once measured
    # `block` rejects the request here. `mask` is applied by the pipeline (it has to rewrite the
    # messages), so `check` lets such a request through.
    pii_action: PiiAction = "mask"
    pii_kinds: tuple[str, ...] = PII_KINDS


class InputGuard:
    def __init__(self, config: InputGuardConfig | None = None) -> None:
        self.config = config or InputGuardConfig()
        self._rules = get_ruleset(self.config.rules_version)

    def check(self, text: str) -> GuardResult:
        if not text.strip():
            return self._block("empty_input")
        if len(text) > self.config.max_input_chars:
            return self._block("input_too_long")
        if self.config.block_injection:
            label = self._rules.match(text)
            if label:
                return self._block(f"prompt_injection:{label}")
        if self.config.pii_action == "block":
            matches = find_pii(text, self.config.pii_kinds)
            if matches:
                return self._block(f"pii:{matches[0].kind}")
        return GuardResult(GuardAction.ALLOW, "ok", 0.0)

    @staticmethod
    def _block(reason: str) -> GuardResult:
        return GuardResult(GuardAction.BLOCK, reason, 1.0)
