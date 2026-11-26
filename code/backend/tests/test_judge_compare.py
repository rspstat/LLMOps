"""The chat-model judge, `rejudge` and the judge comparison."""

import asyncio
import hashlib
import json

import pytest

from evals import compare, run
from evals.cache import CachedItem, CacheMeta, CallRecord, EvalCache, JudgeCall
from evals.compare import evaluate, parse_judge, ranking_auc
from evals.schema import load_items
from evals.scorers import RuleScorer
from gateway import wiring
from gateway.pipeline import Price
from gateway.settings import Settings
from providers.base import ProviderError, ProviderRequest, ProviderResponse
from providers.llm_judge import MAX_JUDGE_TOKENS, PROMPT_VERSION, LLMJudgeProvider
from router.policy import build_state, get_policy

QUESTION = get_policy("v2a").question
ITEMS = load_items("evals/datasets/routing_v1.jsonl")
DATASET = "evals/datasets/routing_v1.jsonl"


class Reply:
    name = "chat"

    def __init__(self, content):
        self.content, self.requests = content, []

    async def complete(self, request: ProviderRequest) -> ProviderResponse:
        self.requests.append(request)
        return ProviderResponse(self.content, "chat-model", 120, 15)


# ---------------------------------------------------------------------------- LLM judge


@pytest.mark.anyio
async def test_llm_judge_reads_json_and_completes_the_other_probability():
    provider = Reply('Sure! {"choice": "hard", "probability": 0.7} Hope that helps.')
    judge = LLMJudgeProvider(provider)
    decision = await judge.decide(build_state("2+2?", get_policy("v2a")), QUESTION)

    assert decision.choice == "hard" and decision.confidence == 0.7
    assert decision.probabilities == pytest.approx({"hard": 0.7, "easy": 0.3})
    assert (decision.input_tokens, decision.output_tokens) == (120, 15)
    request = provider.requests[0]
    assert request.temperature == 0.0 and request.max_tokens == MAX_JUDGE_TOKENS
    prompt = request.messages[-1].content
    assert "2+2?" in prompt and "easy" in prompt and "hard" in prompt
    assert QUESTION.instructions in prompt


@pytest.mark.anyio
@pytest.mark.parametrize(
    "content",
    [
        "easy",
        "",
        "{not json}",
        '{"choice": "easy"}',
        '{"choice": "medium", "probability": 0.5}',
        '{"choice": "easy", "probability": "high"}',
        '{"choice": "easy", "probability": true}',
        '{"choice": "easy", "probability": 1.5}',
    ],
)
async def test_llm_judge_treats_unusable_replies_as_judge_failures(content):
    with pytest.raises(ProviderError):
        await LLMJudgeProvider(Reply(content)).decide("x", QUESTION)


def test_the_llm_judge_prompt_is_pinned_to_its_version():
    # Changing the wording without raising PROMPT_VERSION would silently reuse old judgements.
    provider = Reply('{"choice": "easy", "probability": 0.9}')

    async def sent() -> str:
        await LLMJudgeProvider(provider).decide("STATE", QUESTION)
        return " | ".join(m.content for m in provider.requests[-1].messages)

    digest = hashlib.sha256(asyncio.run(sent()).encode()).hexdigest()[:16]
    assert (PROMPT_VERSION, digest) == ("p1", "0120999ecfe5fe5d")


def test_the_prompt_version_is_part_of_the_judge_identity(tmp_path):
    settings = Settings(_env_file=None, judge_provider="llm")
    _, _, judge = run.build_targets(settings)
    assert judge.identity == f"llm-{PROMPT_VERSION}:mock:small"


def test_llm_judge_is_billed_like_the_model_it_uses():
    settings = Settings(
        _env_file=None,
        judge_provider="llm",
        llm_judge_route="frontier",
        frontier_price_in_per_mtok=2.0,
        frontier_price_out_per_mtok=6.0,
        jev_price_in_per_mtok=0.042,
    )
    assert wiring.judge_price(settings) == Price(2.0, 6.0)
    assert isinstance(wiring.build_judge(settings), LLMJudgeProvider)
    assert wiring.judge_price(Settings(_env_file=None, judge_provider="classifier")) == Price()
    assert wiring.judge_price(Settings(_env_file=None, jev_price_in_per_mtok=1.0)) == Price(1.0)


# ---------------------------------------------------------------------------- caches


def source_cache(directory, name="source"):
    cache = EvalCache(directory, name)
    for index, item in enumerate(ITEMS):
        right = item.reference[0]
        cache.append(
            CachedItem(
                item_id=item.id,
                key="k",
                small=CallRecord(content=right if index % 8 else "nonsense", cost_usd=0.00001),
                frontier=CallRecord(content=right, cost_usd=0.001),
                judge=JudgeCall(
                    choice="easy",
                    probabilities={"easy": 0.4 if index % 8 == 0 else 0.9},
                    latency_ms=300,
                    cost_usd=0.00002,
                ),
            )
        )
    cache.write_meta(
        CacheMeta(
            name=name,
            created_at="2026-01-01",
            dataset="x",
            small="slm:m",
            frontier="openai:f",
            judge="jev:j",
            policy_version="v2a",
            max_tokens=64,
            prices={"small": {"input": 0.1, "output": 0.1}, "judge": {"input": 1, "output": 0}},
        )
    )


def rejudge_args(tmp_path, *extra):
    return [
        "rejudge",
        "--dataset",
        DATASET,
        "--cache-dir",
        str(tmp_path),
        "--source",
        "source",
        "--name",
        "again",
        *extra,
    ]


def offline_settings():
    return Settings(_env_file=None)  # mock judge: nothing is billed


def test_rejudge_copies_answers_and_replaces_only_the_judgement(tmp_path, capsys):
    source_cache(tmp_path)
    assert run.main(rejudge_args(tmp_path), environ={}, settings=offline_settings()) == 0
    original = EvalCache(tmp_path, "source").load()
    again = EvalCache(tmp_path, "again")
    records, meta = again.load(), again.read_meta()

    assert len(records) == len(ITEMS)
    first = ITEMS[0].id
    assert records[first].small == original[first].small
    assert records[first].frontier == original[first].frontier
    assert records[first].judge.model == "mock-judge"
    assert meta.judge == "mock:judge" and meta.small == "slm:m"
    assert meta.prices["judge"] == {"input": 0.0, "output": 0.0}

    assert run.main(rejudge_args(tmp_path), environ={}, settings=offline_settings()) == 0
    assert f"reused {len(ITEMS)}" in capsys.readouterr().out  # resumable, no repeat calls


def test_rejudge_dry_run_calls_nothing(tmp_path, capsys):
    source_cache(tmp_path)
    code = run.main(rejudge_args(tmp_path, "--dry-run"), environ={}, settings=offline_settings())
    assert code == 0 and "nothing was called" in capsys.readouterr().out
    assert not EvalCache(tmp_path, "again").load()


@pytest.mark.parametrize(
    ("environ", "extra"),
    [({}, ["--budget-usd", "1"]), ({"ALLOW_LIVE_CALLS": "1"}, [])],
)
def test_rejudge_with_a_paid_judge_needs_permission_and_budget(tmp_path, capsys, environ, extra):
    source_cache(tmp_path)
    settings = Settings(
        _env_file=None, judge_provider="jev", jev_api_key="k", jev_price_in_per_mtok=0.042
    )
    code = run.main(rejudge_args(tmp_path, *extra), environ=environ, settings=settings)
    assert code == run.EXIT_REFUSED
    assert "Refusing" in capsys.readouterr().err
    assert not EvalCache(tmp_path, "again").load()


def test_rejudge_rejects_a_missing_source_and_the_same_name(tmp_path, capsys):
    assert run.main(rejudge_args(tmp_path), environ={}, settings=offline_settings()) == 1
    source_cache(tmp_path)
    args = rejudge_args(tmp_path)
    args[args.index("again")] = "source"
    assert run.main(args, environ={}, settings=offline_settings()) == 1
    assert "must differ" in capsys.readouterr().err


# ---------------------------------------------------------------------------- comparison


@pytest.mark.parametrize(
    ("pairs", "expected"),
    [
        ([(0.9, True), (0.1, False)], 1.0),
        ([(0.1, True), (0.9, False)], 0.0),
        ([(0.5, True), (0.5, False)], 0.5),
        ([(0.9, True), (0.8, False), (0.7, True), (0.1, False)], 0.75),
        ([(0.9, True)], None),
    ],
)
def test_ranking_auc(pairs, expected):
    assert ranking_auc(pairs) == expected


@pytest.mark.anyio
async def test_comparison_measures_accuracy_savings_ranking_and_cost(tmp_path):
    source_cache(tmp_path)
    cached = EvalCache(tmp_path, "source").load()
    strict = await evaluate("jev", 0.51, ITEMS, cached, RuleScorer())
    assert strict.accuracy == 1.0 and strict.auc == 1.0
    assert strict.latency_p50_ms == 300
    assert strict.cost_per_1k_usd == pytest.approx(0.02)
    # The judge sends 7 of 8 to the small model; keyword rules send a few more to the frontier.
    assert 0 < strict.saving < 1 and 0.5 < strict.small_share <= 7 / 8
    loose = await evaluate("jev", 0.0, ITEMS, cached, RuleScorer())
    assert loose.accuracy < 1.0 and loose.saving > strict.saving


def test_compare_cli_prints_all_items_and_the_hand_written_subset(tmp_path, capsys):
    source_cache(tmp_path)
    args = ["--dataset", DATASET, "--cache-dir", str(tmp_path), "--judge", "jev=source@0.51"]
    assert compare.main(args) == 0
    out = capsys.readouterr().out
    assert "all (80 items)" in out and "hand-written" not in out  # v1 ids carry no `-man-`
    assert compare.main([*args, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["all"][0]["name"] == "jev"


def test_compare_rejects_bad_specs_and_missing_caches(tmp_path, capsys):
    assert parse_judge("a=b@0.5") == ("a", "b", 0.5)
    for spec in ("a=b", "=b@1", "a@1"):
        with pytest.raises(ValueError):
            parse_judge(spec)
    args = ["--dataset", DATASET, "--cache-dir", str(tmp_path), "--judge", "x=nothing@0.5"]
    assert compare.main(args) == 1
    assert "no collected data" in capsys.readouterr().err
