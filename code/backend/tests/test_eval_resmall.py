import asyncio

from evals import resmall
from evals.cache import CachedItem, CacheMeta, CallRecord, EvalCache, JudgeCall
from evals.collect import ModelTarget
from evals.run import main
from evals.schema import EvalItem
from gateway.pipeline import Price
from providers.base import ProviderError, ProviderResponse


class FakeSmall:
    name = "fake"

    def __init__(self, fail_on: str | None = None) -> None:
        self.asked: list[str] = []
        self.fail_on = fail_on

    async def complete(self, request):
        prompt = request.messages[-1].content
        self.asked.append(prompt)
        if self.fail_on and self.fail_on in prompt:
            raise ProviderError("fake: down")
        return ProviderResponse(
            content="42" if "answer" in prompt else "",
            model="local-1b",
            prompt_tokens=5,
            completion_tokens=1,
            finish_reason="stop",
        )


def make_items():
    return [
        EvalItem(
            id=f"it-{n}",
            prompt=f"answer {n}",
            lang="en",
            category="math",
            difficulty="easy",
            answer_type="number",
            reference=["42"],
        )
        for n in range(3)
    ]


def make_source(tmp_path, items):
    cache = EvalCache(tmp_path, "source")
    meta = CacheMeta(
        name="source",
        created_at="2026-12-10T00:00:00+00:00",
        dataset="ds",
        small="slm:hosted-flash@https://api.example/v1",
        frontier="openai:big@https://api.example/v1",
        judge="jev:jev-latest@https://jev.example/v1",
        policy_version="v2a",
        max_tokens=64,
        prices={"small": {"input": 0.1, "output": 0.2}, "frontier": {"input": 1.0, "output": 2.0}},
    )
    cache.write_meta(meta)
    for item in items:
        cache.append(
            CachedItem(
                item_id=item.id,
                key="old",
                small=CallRecord(content="hosted answer", cost_usd=0.001),
                frontier=CallRecord(content="frontier answer", cost_usd=0.01),
                judge=JudgeCall(choice="easy", probabilities={"easy": 0.9, "hard": 0.1}),
            )
        )
    return cache, meta


def target(provider):
    return ModelTarget(provider, "slm:local-1b@http://localhost:8001/v1", Price())


def test_only_the_small_answer_changes_and_the_rest_is_copied(tmp_path):
    items = make_items()
    source, meta = make_source(tmp_path, items)
    out = EvalCache(tmp_path, "local")
    provider = FakeSmall()
    small = target(provider)

    stats = asyncio.run(resmall.resmall(items, source.load(), meta, out, small))

    assert (
        stats.collected == 3 and stats.reused == 0 and provider.asked == [i.prompt for i in items]
    )
    for item_id, record in out.load().items():
        original = source.load()[item_id]
        assert record.small.content == "42" and record.small.model == "local-1b"
        assert record.small.cost_usd == 0.0
        assert record.frontier == original.frontier and record.judge == original.judge
        assert record.key.split("|")[1] == "slm:local-1b@http://localhost:8001/v1"
        assert "openai:big" in record.key and "jev:jev-latest" in record.key
        assert "|64" in record.key  # same token limit as the source


def test_a_second_run_reuses_and_a_different_model_does_not(tmp_path):
    items = make_items()
    source, meta = make_source(tmp_path, items)
    out = EvalCache(tmp_path, "local")
    small = target(FakeSmall())
    asyncio.run(resmall.resmall(items, source.load(), meta, out, small))

    again = FakeSmall()
    stats = asyncio.run(resmall.resmall(items, source.load(), meta, out, target(again)))
    assert stats.reused == 3 and again.asked == []

    other = ModelTarget(FakeSmall(), "slm:other-1b@http://localhost:8001/v1", Price())
    assert len(resmall.pending(items, source.load(), out.load(), meta, other)) == 3
    assert resmall.pending(items, source.load(), out.load(), meta, small) == []


def test_failures_and_empty_answers_are_recorded_not_raised(tmp_path):
    items = make_items()
    items[0] = items[0].model_copy(update={"prompt": "no number here"})  # fake returns ""
    source, meta = make_source(tmp_path, items)
    out = EvalCache(tmp_path, "local")
    small = target(FakeSmall(fail_on="answer 2"))

    stats = asyncio.run(resmall.resmall(items, source.load(), meta, out, small))

    assert stats.failed_items == ["it-2"] and stats.empty_answers == ["it-0"]
    assert out.load()["it-2"].small.error and out.load()["it-1"].small.error is None


def test_items_missing_from_the_source_are_counted(tmp_path):
    items = make_items()
    source, meta = make_source(tmp_path, items[:2])
    stats = asyncio.run(
        resmall.resmall(
            items, source.load(), meta, EvalCache(tmp_path, "local"), target(FakeSmall())
        )
    )
    assert stats.missing == 1 and stats.collected == 2


def test_meta_records_the_new_small_model_and_keeps_the_rest(tmp_path):
    _, meta = make_source(tmp_path, make_items())
    new = resmall.target_meta("local", "2026-12-10T01:00:00+00:00", meta, target(FakeSmall()))
    assert new.small == "slm:local-1b@http://localhost:8001/v1"
    assert new.prices["small"] == {"input": 0.0, "output": 0.0}
    assert new.prices["frontier"] == meta.prices["frontier"]
    assert (new.frontier, new.judge, new.policy_version) == (
        meta.frontier,
        meta.judge,
        meta.policy_version,
    )


def test_cli_refuses_a_hosted_address_before_calling_anything(tmp_path, capsys):
    items = make_items()
    make_source(tmp_path, items)
    code = main(
        [
            "resmall",
            "--source",
            "source",
            "--name",
            "hosted",
            "--cache-dir",
            str(tmp_path),
            "--model",
            "m",
            "--base-url",
            "https://api.example.com/v1",
        ],
        {},
    )
    assert code == 2 and "localhost" in capsys.readouterr().err
    assert not (tmp_path / "hosted.jsonl").exists()
