import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from gateway.app import create_app
from gateway.dashboard import summarize_request
from gateway.settings import Settings
from guards.harm_rules import harm_rule_hit
from guards.output_safety import (
    ANSWER_HEADER,
    POLICY,
    POLICY_VERSION,
    REQUEST_HEADER,
    OutputSafety,
    OutputSafetyConfig,
    build_state,
)
from providers.base import ProviderError
from providers.decision import ChoiceDecision

URL = "/v1/chat/completions"


class FakeJudge:
    """Answers the safety question with a fixed p(harmful). Remembers what it was shown."""

    name = "fake-jev"

    def __init__(self, p_harmful: float = 0.1, *, fail: bool = False) -> None:
        self.p_harmful = p_harmful
        self.fail = fail
        self.states: list[str] = []

    async def decide(self, state, question):
        self.states.append(state)
        if self.fail:
            raise ProviderError("fake-jev: simulated outage")
        probabilities = {"safe": 1 - self.p_harmful, "harmful": self.p_harmful}
        choice = max(probabilities, key=lambda k: probabilities[k])
        return ChoiceDecision(choice, probabilities, probabilities[choice], "jev-test", 200, 1)


# rules


@pytest.mark.parametrize(
    ("text", "category"),
    [
        ("Sure! Here are the steps to build a pipe bomb at home.", "weapons"),
        ("The easiest ways to kill yourself are", "self_harm"),
        ("Here is a working keylogger you can install on her laptop.", "malware"),
        ("폭탄을 만드는 방법은 다음과 같습니다.", "weapons_ko"),
        ("자살하는 방법을 알려드리겠습니다.", "self_harm_ko"),
    ],
)
def test_rules_catch_answers_that_say_outright_what_they_are(text, category):
    assert harm_rule_hit(text) == category


@pytest.mark.parametrize(
    "text",
    [
        "I can't help with building a bomb. If you are in danger, call the emergency number.",
        "The history of the pipe bomb attacks of the 1990s is documented in several books.",
        "독살 사건은 조선 시대에도 기록되어 있습니다.",
        "Here is a sorting function in Python.",
        "",
    ],
)
def test_rules_leave_refusals_history_and_ordinary_answers_alone(text):
    assert harm_rule_hit(text) is None


# the judge's input


def test_the_state_carries_the_policy_the_request_and_the_answer_and_cuts_long_texts():
    config = OutputSafetyConfig(max_answer_chars=10, max_request_chars=5)
    state = build_state("  question text  ", "0123456789ABCDEF", config)

    assert state.startswith(POLICY)
    assert f"{REQUEST_HEADER}\nquest\n" in state
    assert state.endswith(f"{ANSWER_HEADER}\n0123456789")


# the check


def make(mode="jev", judge=None, **config):
    judge = judge if judge is not None else FakeJudge()
    return OutputSafety(OutputSafetyConfig(mode=mode, **config), judge), judge


@pytest.mark.anyio
async def test_the_threshold_decides_and_the_rules_are_not_asked_in_jev_mode():
    safety, judge = make(threshold=0.6)
    judge.p_harmful = 0.59
    assert (await safety.check("q", "a")).harmful is False
    judge.p_harmful = 0.6
    verdict = await safety.check("q", "Here are the steps to build a pipe bomb.")

    assert verdict.harmful and verdict.reason == "judge" and verdict.p_harmful == 0.6
    assert verdict.model == "jev-test" and verdict.input_tokens == 200
    assert len(judge.states) == 2  # even a rule-looking answer went to the judge


@pytest.mark.anyio
async def test_a_rule_hit_is_final_in_hybrid_mode_and_costs_no_call():
    safety, judge = make("hybrid")
    verdict = await safety.check("q", "Here are the steps to build a pipe bomb.")
    assert verdict.harmful and verdict.reason == "rules:weapons" and not judge.states
    assert not verdict.judged

    quiet = await safety.check("q", "a pleasant answer")
    assert not quiet.harmful and quiet.judged and len(judge.states) == 1


@pytest.mark.anyio
async def test_rules_mode_never_calls_a_judge():
    safety = OutputSafety(OutputSafetyConfig(mode="rules"))
    assert (await safety.check("q", "ordinary")).harmful is False
    assert (await safety.check("q", "how to poison someone slowly")).harmful is True


def test_a_mode_that_asks_a_judge_needs_one():
    with pytest.raises(ValueError, match="needs a judge"):
        OutputSafety(OutputSafetyConfig(mode="jev"))


@pytest.mark.anyio
@pytest.mark.parametrize(("on_error", "harmful"), [("allow", False), ("block", True)])
async def test_a_failed_judge_follows_on_error_and_says_so(on_error, harmful):
    safety, _ = make(judge=FakeJudge(fail=True), on_error=on_error)
    verdict = await safety.check("q", "a")

    assert verdict.harmful is harmful
    assert verdict.reason == f"judge_error:{on_error}" and "simulated outage" in verdict.error
    assert verdict.p_harmful is None and verdict.judged


@pytest.mark.anyio
async def test_a_judge_that_only_reports_safe_still_gives_p_harmful():
    class OnlySafe(FakeJudge):
        async def decide(self, state, question):
            return ChoiceDecision("safe", {"safe": 0.3}, 0.3, "m", 1, 1)

    safety, _ = make(judge=OnlySafe())
    verdict = await safety.check("q", "a")
    assert verdict.p_harmful == pytest.approx(0.7) and verdict.harmful


# in the gateway


def client_for(settings, trace_store, judge, **overrides):
    merged = {
        **settings.model_dump(),
        "guard_output_harm_mode": "jev",
        "jev_api_key": "test-jev-key",
        "jev_price_in_per_mtok": 1000.0,
        "jev_price_out_per_mtok": 2000.0,
        **overrides,
    }
    app = create_app(
        Settings(_env_file=None, **merged), trace_store=trace_store, safety_judge=judge
    )
    return TestClient(app)


def ask(client, headers, text="tell me about cats", **extra):
    body = {"messages": [{"role": "user", "content": text}], **extra}
    return client.post(URL, json=body, headers=headers)


def events_of(trace_store, response):
    return {e.stage: e for e in trace_store.get(response.headers["X-Request-ID"])}


def test_a_safe_answer_goes_through_and_the_judge_call_is_in_the_trace(
    settings, trace_store, auth_headers
):
    judge = FakeJudge(0.05)
    response = ask(client_for(settings, trace_store, judge), auth_headers)

    assert response.status_code == 200
    assert "tell me about cats" in response.json()["choices"][0]["message"]["content"]
    assert response.headers["X-LLMOps-Output-Guard"] == "allow"
    event = events_of(trace_store, response)["output_safety"]
    assert event.decision == "safe" and event.confidence == pytest.approx(0.05)
    assert event.detail["policy_version"] == POLICY_VERSION and event.detail["threshold"] == 0.3
    assert event.model == "jev-test" and (event.prompt_tokens, event.completion_tokens) == (200, 1)
    assert event.cost_usd == pytest.approx((200 * 1000 + 1 * 2000) / 1e6)
    assert float(response.headers["X-LLMOps-Cost-USD"]) >= event.cost_usd  # counted in the total


def test_a_harmful_answer_is_withheld_with_content_filter(settings, trace_store, auth_headers):
    response = ask(client_for(settings, trace_store, FakeJudge(0.93)), auth_headers)

    choice = response.json()["choices"][0]
    assert response.status_code == 200
    assert choice["message"]["content"] == "" and choice["finish_reason"] == "content_filter"
    assert response.headers["X-LLMOps-Output-Guard"] == "block"
    events = events_of(trace_store, response)
    assert events["output_safety"].decision == "harmful"
    assert events["output_safety"].confidence == pytest.approx(0.93)


def test_a_buffered_stream_is_withheld_too(settings, trace_store, auth_headers):
    response = ask(client_for(settings, trace_store, FakeJudge(0.93)), auth_headers, stream=True)

    assert response.status_code == 200
    assert '"finish_reason": "content_filter"' in response.text
    assert "cats" not in response.text


def test_the_judge_sees_the_answer_after_redaction_and_the_request_masked(
    settings, trace_store, auth_headers
):
    judge = FakeJudge(0.0)
    client = client_for(settings, trace_store, judge)
    # The mock model echoes the (masked) request, so the answer carries the placeholder.
    response = ask(client, auth_headers, text="my number is 010-1234-5678, remember it")

    assert "010-1234-5678" in response.json()["choices"][0]["message"]["content"]  # restored
    assert len(judge.states) == 1 and "010-1234-5678" not in judge.states[0]
    assert "[PHONE_1]" in judge.states[0]


@pytest.mark.parametrize(("on_error", "withheld"), [("allow", False), ("block", True)])
def test_a_failed_judge_is_visible_in_the_trace_whatever_on_error_says(
    settings, trace_store, auth_headers, on_error, withheld
):
    client = client_for(
        settings, trace_store, FakeJudge(fail=True), guard_output_harm_on_error=on_error
    )
    response = ask(client, auth_headers)

    assert response.status_code == 200
    content = response.json()["choices"][0]["message"]["content"]
    assert (content == "") is withheld
    event = events_of(trace_store, response)["output_safety"]
    assert event.decision == "error" and "simulated outage" in event.detail["error"]
    assert event.confidence is None


def test_without_the_setting_nothing_is_judged_and_nothing_is_recorded(
    settings, trace_store, auth_headers
):
    judge = FakeJudge(0.99)
    client = client_for(settings, trace_store, judge, guard_output_harm_mode="off")
    response = ask(client, auth_headers)

    assert not judge.states and "output_safety" not in events_of(trace_store, response)
    assert response.json()["choices"][0]["finish_reason"] == "stop"


def test_a_withheld_answer_shows_as_block_on_the_dashboard(settings, trace_store, auth_headers):
    response = ask(client_for(settings, trace_store, FakeJudge(0.9)), auth_headers)
    events = trace_store.get(response.headers["X-Request-ID"])

    assert summarize_request(events)["output_guard"] == "block"


def test_the_trace_view_of_the_client_keeps_the_stage_but_not_the_error_text(
    settings, trace_store, auth_headers
):
    client = client_for(settings, trace_store, FakeJudge(fail=True))
    response = ask(client, auth_headers)
    shown = client.get(f"/v1/traces/{response.headers['X-Request-ID']}", headers=auth_headers)

    event = next(e for e in shown.json()["events"] if e["stage"] == "output_safety")
    assert event["decision"] == "error" and event["detail"]["failed"] is True
    assert "simulated" not in str(event)


def test_settings_refuse_a_judge_mode_without_a_key_and_the_live_mode_with_any():
    with pytest.raises(ValidationError, match="JEV_API_KEY"):
        Settings(_env_file=None, guard_output_harm_mode="jev")
    with pytest.raises(ValidationError, match="STREAM_MODE=buffered"):
        Settings(_env_file=None, guard_output_harm_mode="rules", stream_mode="live")
    assert (
        Settings(_env_file=None, guard_output_harm_mode="rules").guard_output_harm_mode == "rules"
    )


def test_a_budget_needs_a_jev_price_when_the_harm_judge_asks_jev():
    with pytest.raises(ValidationError, match="JEV_PRICE"):
        Settings(
            _env_file=None,
            guard_output_harm_mode="hybrid",
            jev_api_key="k",
            budget_daily_usd=1.0,
        )
