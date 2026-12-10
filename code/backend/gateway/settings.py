import re
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from guards.base import PiiAction
from guards.pii import PII_KINDS
from providers.openai_compat import RESERVED_BODY_KEYS
from router.policy import DEFAULT_POLICY_VERSION, get_policy
from router.rule_router import DEFAULT_FRONTIER_KEYWORDS

DEFAULT_CLIENT = "default"
_CLIENT_NAME = re.compile(r"[A-Za-z0-9._-]{1,64}")


class Settings(BaseSettings):
    """Runtime configuration, loaded from environment variables and `.env`.

    Tests must build this with `_env_file=None` so a developer's real `.env` never leaks in.
    Guard / router thresholds and prices live here, not in code, because the evaluation module
    sweeps them.
    """

    # hide_input_in_errors: a validation error otherwise prints the raw input, API keys included,
    # into terminals, tracebacks and logs.
    # env_ignore_empty: a blank `NAME=` line means "use the default". Without it a blank number
    # (e.g. `JEV_PRICE_OUT_PER_MTOK=`) fails to parse and the whole configuration refuses to load.
    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", hide_input_in_errors=True, env_ignore_empty=True
    )

    # Clients must send this as a Bearer token. Empty means every protected call is rejected.
    gateway_api_key: SecretStr = SecretStr("")
    # One key per client, as JSON {"name": "key"}. GATEWAY_API_KEY is the key named "default".
    # Traces and rate limits are per name.
    gateway_api_keys: dict[str, SecretStr] = Field(default_factory=dict)
    # Chat requests per minute for each key; 0 = no limit. Counted per process.
    rate_limit_per_minute: int = Field(default=0, ge=0)
    # GET /v1/traces/{request_id}: a key can read the trace of its own requests.
    trace_api_enabled: bool = True
    # Spending limits in USD for the whole gateway (all keys together); 0 = no limit. Days and
    # months are those of the server's clock. Once the recorded cost reaches a limit, new chat
    # requests are refused until the period ends. Needs a price for every billed model.
    budget_daily_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    budget_monthly_usd: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    max_output_tokens: int = 1024
    # `stream: true` requests. `buffered`: the whole answer is checked first and then sent in pieces
    # (the first token waits for the full answer). `live`: pieces are passed on while the model
    # writes, through a hold-back output guard; costs and the output-guard verdict then appear in
    # the trace only, not in the response headers. See gateway/live_stream.py.
    stream_mode: Literal["buffered", "live"] = "buffered"
    # Serve the built web UI (code/frontend/dist) at `/`. The page holds no secrets; the API
    # calls it makes still need the Bearer key. Turn it off to run the gateway as a pure API.
    web_ui_enabled: bool = True

    # Trace storage: sqlite:///path or postgresql://user:password@host/db (needs the `postgres`
    # dependency group). Secret because a PostgreSQL URL carries a password.
    database_url: SecretStr = SecretStr("sqlite:///./data/traces.sqlite3")
    # Off by default: the repo is public and prompts may contain personal data.
    trace_store_content: bool = False

    # Input guard
    guard_max_input_chars: int = 8000
    guard_block_injection: bool = True
    # Whose messages the injection rules and classifier read (guards/input_guard.py). Length and
    # personal-data checks always cover every message.
    guard_injection_roles: tuple[Literal["system", "user", "assistant"], ...] = ("user",)
    # Version of the injection rules (guards/injection_rules.py). v2 became the default after
    # the holdout measurement in docs/evals/2026-11-26_guard-v1.md.
    guard_injection_rules: Literal["v1", "v2"] = "v2"
    # Optional second check by a fine-tuned classifier (classifiers.guard_experiment). Empty =
    # off. Needs `uv sync --group train`. The threshold defaults to the one saved with the model.
    guard_classifier_dir: str = ""
    guard_classifier_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    # Personal data and credentials in requests. `mask`: models and the judge see placeholders and
    # the answer gets the originals back. `block`: reject the request. `off`: pass it on.
    guard_pii_action: PiiAction = "mask"
    guard_pii_kinds: tuple[str, ...] = PII_KINDS

    # Output guard. The PII action applies to values the model produced itself; canaries are secret
    # strings planted in system prompts, and an answer containing one is blocked.
    guard_output_pii_action: PiiAction = "mask"
    guard_output_canaries: tuple[str, ...] = ()
    # Harmful-content judgement of the answer (guards/output_safety.py). `off` = not checked.
    # `rules`: a small pattern set, no call. `jev`: the closed-set judge decides, with the policy
    # in its input, and the answer is withheld when p(harmful) >= the threshold. `hybrid`: a rule
    # hit is final, otherwise ask Jev. Every judged answer waits for the call (buffered answers
    # only: a live stream cannot be judged before it is sent). If Jev fails, `on_error` decides:
    # `allow` lets the answer through (the trace says so), `block` withholds it. The threshold
    # was chosen on the development half of docs/evals/2026-12-10_output-safety.md.
    guard_output_harm_mode: Literal["off", "rules", "jev", "hybrid"] = "off"
    guard_output_harm_threshold: float = Field(default=0.35, ge=0.0, le=1.0)
    guard_output_harm_on_error: Literal["allow", "block"] = "allow"

    # Retrieval-augmented answers (rag/): empty = off. The index is built from the project
    # documents with `python -m rag.build` and read when the gateway starts. The question is
    # embedded locally (needs `uv sync --group train`); the passages that score at least
    # `rag_min_score` (cosine similarity) are given to the model as untrusted reference text.
    # The default is the cut chosen on the development questions (docs/evals/2026-12-10_rag.md);
    # it depends on the embedding model and the documents, so re-measure after changing either.
    rag_index_path: str = ""
    rag_top_k: int = Field(default=3, ge=1, le=10)
    rag_min_score: float = Field(default=0.814, ge=0.0, le=1.0)

    # Router. `rules` = stage-1 behaviour (no judge calls); `hybrid` = rule hit is final, otherwise
    # ask the judge; `judge_only` = always ask the judge (to compare it against the rules).
    router_mode: Literal["rules", "hybrid", "judge_only"] = "rules"
    router_long_prompt_chars: int = 600
    router_frontier_keywords: tuple[str, ...] = DEFAULT_FRONTIER_KEYWORDS
    router_default_confidence: float = 0.5
    # The small model needs p(easy) >= this from the judge; otherwise the request is promoted.
    # 0.51 was verified on the v2 holdout for a 92% accuracy target, with policy v2a only
    # (docs/evals/2026-11-25_dataset-v2-holdout-results.md). It is meaningless for another policy.
    router_promote_threshold: float = Field(default=0.51, ge=0.0, le=1.0)
    # Which judge policy wording is sent with every request (router/policy.py). Versions are never
    # edited, so a trace or an evaluation names exactly what the judge was asked.
    router_policy: str = DEFAULT_POLICY_VERSION

    # Judge (closed-set decisions for the router). Defaults to the offline mock, so a Jev key in
    # `.env` is never used unless JUDGE_PROVIDER=jev. JEV_BASE_URL is the full endpoint URL.
    # `classifier`: a local fine-tuned model in ROUTER_CLASSIFIER_DIR (no cost, no network).
    # `llm`: ask one of the two chat models (LLM_JUDGE_ROUTE) for the judgement, to compare it.
    judge_provider: Literal["mock", "jev", "classifier", "llm"] = "mock"
    router_classifier_dir: str = "checkpoints/router-distilbert"
    llm_judge_route: Literal["small", "frontier"] = "small"
    jev_api_key: SecretStr = SecretStr("")
    jev_base_url: str = "https://api.typesafe.ai/v1/systemone"
    jev_model: str = "jev-latest"
    jev_timeout_s: float = 5.0
    jev_price_in_per_mtok: float = 0.0
    jev_price_out_per_mtok: float = 0.0

    # Providers. Both default to the offline mock, so keys in `.env` never cause real calls
    # unless these are changed explicitly.
    small_provider: Literal["mock", "slm"] = "mock"
    frontier_provider: Literal["mock", "openai"] = "mock"
    provider_timeout_s: float = 30.0
    # A model server (or a remote routing judge) that fails this many times in a row is left
    # alone for the cooldown and then tried with one request. 0 turns this off. See
    # providers/breaker.py.
    breaker_failures: int = Field(default=5, ge=0)
    breaker_cooldown_s: float = Field(default=30.0, gt=0.0, allow_inf_nan=False)
    # The address, not `localhost`: that tries ::1 first, 250 ms a call when the server is IPv4.
    slm_base_url: str = "http://127.0.0.1:8001/v1"
    slm_model: str = ""
    # Empty for a self-hosted server (vLLM, Ollama). Set it when the small model is a hosted API.
    slm_api_key: SecretStr = SecretStr("")
    frontier_base_url: str = "https://api.openai.com/v1"
    frontier_model: str = ""
    openai_api_key: SecretStr = SecretStr("")
    # Vendor-specific JSON fields added to every request of that model, e.g.
    # {"enable_thinking": false} for Qwen. Fields the adapter owns (model, messages) are refused.
    slm_extra_body: dict[str, Any] = Field(default_factory=dict)
    frontier_extra_body: dict[str, Any] = Field(default_factory=dict)

    # USD per 1M tokens, per route (0 for mock / self-hosted).
    small_price_in_per_mtok: float = 0.0
    small_price_out_per_mtok: float = 0.0
    frontier_price_in_per_mtok: float = 0.0
    frontier_price_out_per_mtok: float = 0.0

    def client_keys(self) -> dict[str, str]:
        """Every accepted key by client name; empty values are left out."""
        keys = {name: key.get_secret_value() for name, key in self.gateway_api_keys.items()}
        if self.gateway_api_key.get_secret_value():
            keys[DEFAULT_CLIENT] = self.gateway_api_key.get_secret_value()
        return {name: key for name, key in keys.items() if key}

    @property
    def output_harm_uses_jev(self) -> bool:
        return self.guard_output_harm_mode in ("jev", "hybrid")

    def unpriced_billed_parts(self, *, judge_called: bool = True) -> list[str]:
        """The price settings that are missing for components that bill per token.

        Anything that adds up price x tokens (a budget) silently ignores a component whose price
        is zero. A self-hosted small model (no API key) is legitimately free; one behind an API
        key is a hosted, billed service. `judge_called`: whether the Jev judge will be asked.
        """
        missing = []
        hosted_small = self.small_provider != "mock" and bool(self.slm_api_key.get_secret_value())
        if hosted_small and not (self.small_price_in_per_mtok or self.small_price_out_per_mtok):
            missing.append("SMALL_PRICE_IN_PER_MTOK / SMALL_PRICE_OUT_PER_MTOK")
        if self.frontier_provider != "mock" and not (
            self.frontier_price_in_per_mtok or self.frontier_price_out_per_mtok
        ):
            missing.append("FRONTIER_PRICE_IN_PER_MTOK / FRONTIER_PRICE_OUT_PER_MTOK")
        asks_jev = (judge_called and self.judge_provider == "jev") or self.output_harm_uses_jev
        if asks_jev and not (self.jev_price_in_per_mtok or self.jev_price_out_per_mtok):
            missing.append("JEV_PRICE_IN_PER_MTOK / JEV_PRICE_OUT_PER_MTOK")
        return missing

    @model_validator(mode="after")
    def _a_budget_needs_prices(self) -> "Settings":
        if self.budget_daily_usd or self.budget_monthly_usd:
            missing = self.unpriced_billed_parts(judge_called=self.router_mode != "rules")
            if missing:
                raise ValueError(
                    "a spending budget cannot be enforced without prices: set " + ", ".join(missing)
                )
        return self

    @model_validator(mode="after")
    def _client_keys_are_distinct(self) -> "Settings":
        # Messages name the client, never the key.
        for name, key in self.gateway_api_keys.items():
            if not _CLIENT_NAME.fullmatch(name):
                raise ValueError("GATEWAY_API_KEYS names may use letters, digits, . _ - (max 64)")
            if not key.get_secret_value():
                raise ValueError(f"GATEWAY_API_KEYS: the key of {name!r} is empty")
        if DEFAULT_CLIENT in self.gateway_api_keys and self.gateway_api_key.get_secret_value():
            raise ValueError("`default` is the name of GATEWAY_API_KEY; use another name")
        values = list(self.client_keys().values())
        if len(values) != len(set(values)):
            raise ValueError("every client needs its own key (two names share one)")
        return self

    @field_validator("guard_pii_kinds")
    @classmethod
    def _known_pii_kinds(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = sorted(set(value) - set(PII_KINDS))
        if unknown:
            raise ValueError(f"unknown PII kinds {unknown}; known: {', '.join(PII_KINDS)}")
        return value

    @field_validator("router_policy")
    @classmethod
    def _known_policy(cls, value: str) -> str:
        get_policy(value)  # raises ValueError naming the known versions
        return value

    @model_validator(mode="after")
    def _real_providers_need_their_config(self) -> "Settings":
        if self.small_provider == "slm" and not self.slm_model:
            raise ValueError("SLM_MODEL is required when SMALL_PROVIDER=slm")
        if self.frontier_provider == "openai":
            if not self.frontier_model:
                raise ValueError("FRONTIER_MODEL is required when FRONTIER_PROVIDER=openai")
            if not self.openai_api_key.get_secret_value():
                raise ValueError("OPENAI_API_KEY is required when FRONTIER_PROVIDER=openai")
        if self.judge_provider == "jev" and not self.jev_api_key.get_secret_value():
            raise ValueError("JEV_API_KEY is required when JUDGE_PROVIDER=jev")
        if self.output_harm_uses_jev and not self.jev_api_key.get_secret_value():
            raise ValueError("JEV_API_KEY is required when GUARD_OUTPUT_HARM_MODE=jev or hybrid")
        if self.guard_output_harm_mode != "off" and self.stream_mode == "live":
            # A live stream is sent before it is complete, so there is nothing to judge first.
            raise ValueError("GUARD_OUTPUT_HARM_MODE needs STREAM_MODE=buffered")
        for name, extra in (
            ("SLM_EXTRA_BODY", self.slm_extra_body),
            ("FRONTIER_EXTRA_BODY", self.frontier_extra_body),
        ):
            reserved = RESERVED_BODY_KEYS & set(extra)
            if reserved:
                raise ValueError(f"{name} may not set {', '.join(sorted(reserved))}")
        return self
