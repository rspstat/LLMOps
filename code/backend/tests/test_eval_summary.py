import asyncio
import json
from dataclasses import replace

import pytest

from evals import summary
from evals.cache import CacheMeta, EvalCache
from evals.collect import key_from_parts
from evals.metrics import summarize
from evals.recommend import Candidate
from evals.replay import ConfigSpec, replay
from evals.scorers import RuleScorer
from gateway.settings import Settings
from tests.test_eval_replay import make_cached, make_item

ADDRESS = "https://ws-secret0123456789.example.test/compatible-mode/v1+extra:abc"
COMMITTED = json.loads(summary.OUTPUT.read_text(encoding="utf-8"))


def test_only_the_model_name_of_an_identity_is_kept():
    assert summary.model_name(f"slm:tiny-1@{ADDRESS}") == "tiny-1"
    assert summary.model_name("classifier:tfidf") == "tfidf"


def candidate(tau: float, saving: float, accuracy: float = 0.95) -> Candidate:
    items = [make_item("a", "easy", "plain a")]
    cached = {"a": make_cached("a", small_ok=True, p_easy=0.9)}
    spec = ConfigSpec("x", "hybrid", tau)
    row = summarize(spec, asyncio.run(replay(items, cached, spec, RuleScorer())))
    row = replace(row, accuracy=accuracy, cost_saving_vs_frontier=saving)
    return Candidate(row, 0.9, True)


def test_the_curve_drops_points_that_would_overlap_but_keeps_chosen_and_last():
    rows = [(0.1, 0.5), (0.2, 0.5), (0.3, 0.5001), (0.4, 0.3), (0.5, 0.3), (0.6, 0.3)]
    points = summary.thin_curve([candidate(tau, saving) for tau, saving in rows], [0.2])
    assert [p["tau"] for p in points] == [0.1, 0.2, 0.4, 0.6]
    assert points[2] == {"tau": 0.4, "saving": 0.3, "accuracy": 0.95}


# --- building from caches ---------------------------------------------------------------------


def write_dataset(directory, name: str, prefix: str):
    items = [make_item(f"{prefix}-man-{i}", "easy", f"plain {prefix} {i}") for i in range(30)]
    items += [make_item(f"{prefix}-gen-{i}", "easy", f"plain {prefix} g{i}") for i in range(30)]
    lines = "".join(item.model_dump_json() + "\n" for item in items)
    (directory / f"{name}.jsonl").write_text(lines, encoding="utf-8")
    return items


def write_cache(directory, name: str, items, judge: str, small="tiny-1"):
    meta = CacheMeta(
        name=name,
        created_at="2026-11-25T00:00:00+00:00",
        dataset="d",
        small=f"slm:{small}@{ADDRESS}",
        frontier=f"openai:big-1@{ADDRESS}",
        judge=judge,
        policy_version="v2a",
        max_tokens=64,
    )
    cache = EvalCache(directory, name)
    cache.write_meta(meta)
    for index, item in enumerate(items):
        # The judge is fairly good: wrong answers get lower scores, except two of them.
        wrong = index % 10 == 9
        p_easy = 0.99 - (index % 7) / 100 if not wrong or index < 20 else 0.55
        record = make_cached(item.id, small_ok=not wrong, p_easy=p_easy)
        key = key_from_parts(item, meta.small, meta.frontier, meta.judge, "v2a", 64)
        cache.append(record.model_copy(update={"key": key}))


@pytest.fixture
def collected(tmp_path, monkeypatch):
    datasets, caches = tmp_path / "datasets", tmp_path / "cache"
    datasets.mkdir()
    dev = write_dataset(datasets, summary.DEV, "dev")
    hold = write_dataset(datasets, summary.HOLDOUT, "hold")
    monkeypatch.setattr(summary, "JUDGES", {"jev": ("dev-j", "hold-j")})
    write_cache(caches, "dev-j", dev, f"jev:j@{ADDRESS}")
    write_cache(caches, "hold-j", hold, f"jev:j@{ADDRESS}")
    return datasets, caches, dev, hold


@pytest.mark.anyio
async def test_the_routing_part_is_built_from_the_caches_without_addresses(collected):
    datasets, caches, _, _ = collected
    result = await summary.routing(datasets, caches)
    assert result["models"] == {"small": "tiny-1", "frontier": "big-1"}
    assert result["holdout"]["items"] == 60 and result["holdout"]["hand_written"] == 30
    assert result["holdout"]["baselines"]["all_frontier"]["saving"] == 0.0
    assert [j["judge"] for j in result["judges"]] == ["jev"]
    assert result["choices"] and result["curves"][0]["points"]
    for choice in result["choices"]:
        measured = choice["holdout"]
        assert measured["accuracy"] == pytest.approx(measured["correct"] / measured["n"], abs=1e-6)
        for target in choice["targets"]:
            assert target["passed"] == (measured["lower"] >= target["target"])
    text = json.dumps(result)
    assert "ws-secret" not in text and "://" not in text


@pytest.mark.anyio
async def test_a_cache_that_does_not_cover_the_dataset_is_refused(collected):
    datasets, caches, dev, _ = collected
    (caches / "dev-j.jsonl").write_text("", encoding="utf-8")
    write_cache(caches, "dev-j", dev[:-1], f"jev:j@{ADDRESS}")
    with pytest.raises(summary.SummaryError, match="does not cover"):
        await summary.routing(datasets, caches)


@pytest.mark.anyio
async def test_caches_of_different_models_are_not_mixed(collected):
    datasets, caches, _, hold = collected
    (caches / "hold-j.jsonl").write_text("", encoding="utf-8")
    write_cache(caches, "hold-j", hold, f"jev:j@{ADDRESS}", small="tiny-2")
    with pytest.raises(summary.SummaryError, match="same two models"):
        await summary.routing(datasets, caches)


def test_a_missing_cache_is_an_error_message_not_a_traceback(tmp_path, capsys):
    assert summary.main(["--cache-dir", str(tmp_path), "--out", str(tmp_path / "o.json")]) == 2
    assert "nothing collected" in capsys.readouterr().err
    assert not (tmp_path / "o.json").exists()


# --- the committed file, which the web page shows ---------------------------------------------


def walk(value):
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from walk(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from walk(inner)
    else:
        yield value


def test_the_committed_summary_holds_no_address_key_or_text():
    for leaf in walk(COMMITTED):
        if isinstance(leaf, str):
            assert len(leaf) <= 40, leaf  # names and dates, never a prompt or an answer
            for secret in ("://", "ws-", "aliyun", "@", "sk-"):
                assert secret not in leaf


def test_the_committed_numbers_are_those_of_the_reports():
    """docs/evals/2026-11-26_router-classifier.md, llm-judge.md and guard-v1.md."""
    routing, guard = COMMITTED["routing"], COMMITTED["guard"]
    choices = {(c["judge"], round(c["tau"], 3)): c for c in routing["choices"]}
    jev = choices[("jev", 0.51)]["holdout"]
    assert (jev["correct"], jev["n"], round(jev["saving"], 3)) == (382, 400, 0.516)
    assert [t["passed"] for t in choices[("jev", 0.77)]["targets"]] == [False]
    assert choices[("llm", 0.9)]["holdout"]["correct"] == 370
    assert routing["holdout"]["baselines"]["all_frontier"]["accuracy"] == 0.985
    assert {j["judge"]: round(j["auc"], 3) for j in routing["judges"]} == {
        "jev": 0.810,
        "tfidf": 0.848,
        "distilbert": 0.796,
        "llm": 0.708,
    }
    flagged = {d["detector"]: d["detection"]["flagged"] for d in guard["detectors"]}
    assert flagged == {
        "rules_v1": 0,
        "rules_v2": 60,
        "tfidf": 57,
        "distilbert": 125,
        "rules_v2+distilbert": 148,
    }
    assert (guard["attacks"], guard["benign"]) == (252, 320)
    assert all(d["false_positive"]["flagged"] == 0 for d in guard["detectors"])


def test_the_default_shown_is_the_gateways_default():
    choice = COMMITTED["routing"]["default_choice"]
    assert choice == summary.DEFAULT_CHOICE
    assert choice["tau"] == Settings(_env_file=None).router_promote_threshold
    assert any(
        c["judge"] == choice["judge"] and round(c["tau"], 3) == choice["tau"]
        for c in COMMITTED["routing"]["choices"]
    )
