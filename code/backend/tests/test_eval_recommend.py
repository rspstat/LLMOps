import json

import httpx
import pytest

from evals import run
from evals.cache import CacheMeta, EvalCache
from evals.collect import key_from_parts
from evals.recommend import (
    MockCacheError,
    candidate_taus,
    lower_bound,
    recommend,
    render_text,
    required_items,
    to_dict,
    verify,
)
from evals.scorers import RuleScorer
from tests.test_eval_replay import make_cached, make_item

SCORER = RuleScorer()
Z95 = 1.6448536  # one-sided 95%


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    """Nothing in this module may reach the network, even by accident."""

    def boom(*args, **kwargs):
        raise AssertionError("recommend test attempted real network access")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", boom)


def make_meta(policy="v2a", judge="jev:j", small="slm:tiny", frontier="openai:big") -> CacheMeta:
    return CacheMeta(
        name="r",
        created_at="2026-11-25T00:00:00+00:00",
        dataset="abc",
        small=small,
        frontier=frontier,
        judge=judge,
        policy_version=policy,
        max_tokens=64,
    )


def build(prefix: str, groups):
    """Items and cache records from (count, judge p(easy), small model right?) groups.

    The frontier model is always right. Per item: small $0.001, frontier $0.010, judge $0.0005.
    """
    items, cached = [], {}
    for count, p_easy, small_ok in groups:
        for _ in range(count):
            item_id = f"{prefix}{len(items)}"
            items.append(make_item(item_id, "easy", f"plain {item_id}"))
            cached[item_id] = make_cached(item_id, small_ok=small_ok, p_easy=p_easy)
    return items, cached


def stamp(items, cached, meta):
    """The records, stamped with the key the metadata would produce (so none count as stale)."""
    return {
        i.id: cached[i.id].model_copy(
            update={
                "key": key_from_parts(
                    i, meta.small, meta.frontier, meta.judge, meta.policy_version, meta.max_tokens
                )
            }
        )
        for i in items
    }


# 60 items. tau 0.99 sends 30 to the small model (all right), 0.9 sends 45 (all right),
# 0.8 sends 55 (10 wrong). The last 5 the judge calls hard.
SELECT_GROUPS = [(30, 0.99, True), (15, 0.90, True), (10, 0.80, False), (5, 0.30, False)]


async def choose(floor, groups=SELECT_GROUPS, **kwargs):
    items, cached = build("s", groups)
    return await recommend(items, cached, SCORER, floor=floor, **kwargs)


# --- statistics -------------------------------------------------------------------------------


def test_the_lower_bound_of_a_perfect_record_is_n_over_n_plus_z_squared():
    assert lower_bound(80, 80, 0.95) == pytest.approx(80 / (80 + Z95**2), abs=1e-6)


def test_the_lower_bound_of_78_of_80_matches_the_hand_calculation():
    assert lower_bound(78, 80, 0.95) == pytest.approx(0.9271, abs=1e-3)


def test_nothing_observed_means_nothing_is_vouched_for():
    assert lower_bound(0, 0, 0.95) == 0.0


@pytest.mark.parametrize("confidence", [0.5, 0.4, 1.0, 1.5])
def test_confidence_must_lie_strictly_between_one_half_and_one(confidence):
    with pytest.raises(ValueError, match="confidence"):
        lower_bound(5, 10, confidence)


def test_required_items_for_a_perfect_record_match_the_closed_form():
    # n / (n + z^2) >= floor  <=>  n >= z^2 * floor / (1 - floor)
    assert required_items(1.0, 0.95, 0.95) == 52
    assert required_items(1.0, 0.99, 0.95) == 268
    assert lower_bound(268, 268, 0.95) >= 0.99 > lower_bound(267, 267, 0.95)


def test_no_amount_of_data_helps_when_the_accuracy_is_not_above_the_target():
    assert required_items(0.90, 0.95, 0.95) is None
    assert required_items(0.95, 0.95, 0.95) is None


def test_an_accuracy_barely_above_the_target_needs_more_items_than_the_search_limit():
    assert required_items(0.951, 0.95, 0.95) is None


# --- choosing ---------------------------------------------------------------------------------


def test_candidates_are_the_easy_probabilities_the_judge_actually_gave():
    items, cached = build("s", SELECT_GROUPS + [(1, None, True)])  # one judge call failed
    assert candidate_taus(items, cached) == [0.8, 0.9, 0.99]  # hard (0.3) and failed are out


@pytest.mark.anyio
async def test_the_cheapest_threshold_that_clears_the_bound_wins():
    rec = await choose(0.90)
    assert rec.chosen.name == "hybrid@0.9"
    by_name = {c.name: c for c in rec.candidates}
    assert by_name["hybrid@0.99"].acceptable and by_name["hybrid@0.9"].acceptable
    assert not by_name["hybrid@0.8"].acceptable  # 50 of 60 right: far below 90%
    # 60 of 60 right at n=60; cost 0.03 judge + 0.045 small + 0.15 frontier vs 0.6 all-frontier
    assert rec.chosen.lower == pytest.approx(60 / (60 + Z95**2), abs=1e-6)
    assert rec.chosen.summary.cost_total == pytest.approx(0.225)
    assert rec.chosen.summary.cost_saving_vs_frontier == pytest.approx(1 - 0.225 / 0.6)
    assert rec.frontier.summary.cost_total == pytest.approx(0.6)


@pytest.mark.anyio
async def test_equal_cost_prefers_the_higher_more_cautious_threshold():
    items, cached = build("s", SELECT_GROUPS)
    extra = make_cached("tie", small_ok=True, p_easy=0.85)
    same_price = {"cost_usd": 0.005}  # small and frontier cost the same, so routing it is free
    extra = extra.model_copy(
        update={
            "small": extra.small.model_copy(update=same_price),
            "frontier": extra.frontier.model_copy(update=same_price),
        }
    )
    items.append(make_item("tie", "easy", "plain tie"))
    cached["tie"] = extra
    rec = await recommend(items, cached, SCORER, floor=0.90)
    by_name = {c.name: c for c in rec.candidates}
    assert by_name["hybrid@0.85"].summary.cost_total == pytest.approx(
        by_name["hybrid@0.9"].summary.cost_total
    )
    assert rec.chosen.name == "hybrid@0.9"


@pytest.mark.anyio
async def test_an_unreachable_target_names_the_promising_candidate_and_the_items_it_would_take():
    rec = await choose(0.99)
    assert rec.chosen is None
    assert rec.promising.name == "hybrid@0.9"  # cheapest one whose accuracy (100%) reaches 99%
    assert rec.required_items == 268
    text = render_text(rec)
    assert "선택: 없음" in text and "약 268개" in text and "`hybrid@0.9`" in text


@pytest.mark.anyio
async def test_when_accuracy_is_below_the_target_more_items_cannot_help_and_the_text_says_so():
    rec = await choose(0.95, groups=[(30, 0.99, False), (30, 0.30, False)])
    assert rec.chosen is None and rec.promising is None and rec.required_items is None
    assert "항목을 늘려도 보장할 수 없다" in render_text(rec)


@pytest.mark.anyio
async def test_it_says_so_when_even_the_frontier_model_cannot_be_vouched_for():
    items, cached = build("s", [(18, 0.99, True), (2, 0.99, True)])
    wrong = {"content": "no"}
    for item_id in ("s18", "s19"):  # the frontier model got two of 20 wrong
        record = cached[item_id]
        cached[item_id] = record.model_copy(
            update={"frontier": record.frontier.model_copy(update=wrong)}
        )
    rec = await recommend(items, cached, SCORER, floor=0.95)
    assert not rec.frontier.acceptable and rec.frontier.summary.accuracy == pytest.approx(0.9)
    assert "상용 단독조차" in render_text(rec)


@pytest.mark.anyio
async def test_a_small_sample_always_carries_a_warning():
    rec = await choose(0.90)
    assert rec.n_items == 60 and any("60개뿐" in w for w in rec.warnings)


@pytest.mark.anyio
async def test_an_accuracy_equal_to_the_target_is_not_a_promising_candidate():
    # 27 of 30 right is exactly 90%: more data can never lift its lower bound to 90%.
    rec = await choose(0.90, groups=[(27, 0.99, True), (3, 0.99, False)])
    assert rec.chosen is None and rec.promising is None and rec.required_items is None
    assert "항목을 늘려도 보장할 수 없다" in render_text(rec)


@pytest.mark.anyio
async def test_the_table_always_shows_the_rows_the_text_talks_about():
    # 16 candidates (tau 0.84 .. 0.99) on 30 items. Only tau 0.84 routes the one wrong small answer
    # (29 of 30 right); the 15 others are 30 of 30. No target of 95% is vouched for at n=30, and
    # the cheapest candidate above 95% is the one with the *lower* bound, ranked 16th of 16.
    groups = [(1, round(0.99 - k * 0.01, 2), True) for k in range(15)]
    groups += [(1, 0.84, False), (14, 0.30, False)]
    rec = await choose(0.95, groups=groups)
    assert len(rec.candidates) == 16 and rec.chosen is None
    assert rec.promising.name == "hybrid@0.84"
    text = render_text(rec)
    assert "`hybrid@0.84`" in text and "중 하한이 높은 12개만 표시" in text
    assert text.count("| `hybrid@") == 12


@pytest.mark.anyio
@pytest.mark.parametrize("floor", [0, 1, 1.5, -0.1])
async def test_the_target_must_be_a_fraction_between_zero_and_one(floor):
    with pytest.raises(ValueError, match="min accuracy"):
        await choose(floor)


@pytest.mark.anyio
async def test_an_offline_mock_cache_is_refused():
    items, cached = build("s", SELECT_GROUPS)
    with pytest.raises(MockCacheError, match="판정기"):
        await recommend(items, cached, SCORER, floor=0.9, meta=make_meta(judge="mock-judge"))


@pytest.mark.anyio
async def test_the_text_output_gives_a_pasteable_setting_for_the_policy_it_was_measured_with():
    items, cached = build("s", SELECT_GROUPS)
    meta = make_meta(policy="v2a")
    rec = await recommend(items, stamp(items, cached, meta), SCORER, floor=0.9, meta=meta)
    assert "ROUTER_PROMOTE_THRESHOLD=0.9  ROUTER_POLICY=v2a" in render_text(rec)


# --- verification on a separate set -----------------------------------------------------------


@pytest.mark.anyio
async def test_verification_is_measured_on_the_separate_set_and_decides_the_guarantee():
    rec = await choose(0.90)  # chosen: hybrid@0.9
    items, cached = build("v", [(30, 0.95, True)])  # all 30 go to the small model, all right
    v = await verify(rec, items, cached, SCORER, cache_name="hold")
    assert v.n_scored == 30 and v.n_correct == 30
    assert v.lower == pytest.approx(
        30 / (30 + Z95**2), abs=1e-6
    )  # nothing from the 60 selection items
    assert v.passed  # 0.917 >= 0.90
    rec.verification = v
    text = render_text(rec)
    assert "통과" in text and "ROUTER_PROMOTE_THRESHOLD=0.9" in text


@pytest.mark.anyio
async def test_a_threshold_that_fails_on_fresh_data_is_reported_as_not_vouched_for():
    rec = await choose(0.90)
    items, cached = build("v", [(27, 0.95, True), (3, 0.95, False)])  # 27 of 30 right
    v = await verify(rec, items, cached, SCORER, cache_name="hold")
    assert v.accuracy == pytest.approx(0.9) and not v.passed
    rec.verification = v
    text = render_text(rec)
    assert "불합격" in text and "설정: 권하지 않는다" in text
    assert "ROUTER_PROMOTE_THRESHOLD" not in text  # nothing to copy into a config


@pytest.mark.anyio
async def test_verification_refuses_a_cache_collected_under_another_judge_policy():
    rec = await choose(0.90)
    items, cached = build("v", [(30, 0.95, True)])
    with pytest.raises(ValueError, match="judge policy v1"):
        await verify(
            rec,
            items,
            stamp(items, cached, make_meta(policy="v1")),
            SCORER,
            cache_name="hold",
            meta=make_meta(policy="v1"),
            selection_meta=make_meta(policy="v2a"),
        )


@pytest.mark.anyio
async def test_there_is_nothing_to_verify_when_no_threshold_was_chosen():
    rec = await choose(0.99)
    items, cached = build("v", [(30, 0.95, True)])
    with pytest.raises(ValueError, match="nothing to verify"):
        await verify(rec, items, cached, SCORER, cache_name="hold")


@pytest.mark.anyio
async def test_the_json_form_carries_the_same_numbers_as_the_text():
    rec = await choose(0.90)
    data = json.loads(json.dumps(to_dict(rec)))
    assert data["chosen"]["name"] == "hybrid@0.9" and data["chosen"]["tau"] == 0.9
    assert data["n_items"] == 60 and data["verification"] is None
    assert [c["name"] for c in data["candidates"]] == ["hybrid@0.8", "hybrid@0.9", "hybrid@0.99"]


# --- command line -----------------------------------------------------------------------------


def write_dataset(path, items):
    path.write_text("".join(i.model_dump_json() + "\n" for i in items), encoding="utf-8")


def write_cache(cache_dir, name, items, cached, meta):
    cache = EvalCache(cache_dir, name)
    cache.write_meta(meta)
    for record in stamp(items, cached, meta).values():
        cache.append(record)


@pytest.fixture
def workspace(tmp_path):
    """A selection set, a verification set and their caches under tmp_path."""
    meta = make_meta()
    sel_items, sel_cached = build("s", SELECT_GROUPS)
    ver_items, ver_cached = build("v", [(30, 0.95, True)])
    cache_dir = tmp_path / "cache"
    write_dataset(tmp_path / "sel.jsonl", sel_items)
    write_dataset(tmp_path / "ver.jsonl", ver_items)
    write_cache(cache_dir, "sel", sel_items, sel_cached, meta)
    write_cache(cache_dir, "ver", ver_items, ver_cached, meta)
    return tmp_path


def recommend_cli(ws, *extra, name="sel"):
    argv = [
        "recommend",
        "--dataset", str(ws / "sel.jsonl"),
        "--name", name,
        "--cache-dir", str(ws / "cache"),
        *extra,
    ]  # fmt: skip
    return run.main(argv, {})


def test_cli_prints_the_chosen_threshold_and_exits_zero(workspace, capsys):
    assert recommend_cli(workspace, "--min-accuracy", "0.9") == 0
    out = capsys.readouterr().out
    assert "ROUTER_PROMOTE_THRESHOLD=0.9" in out and "선택: `hybrid@0.9`" in out


def test_cli_exits_three_when_no_threshold_can_be_vouched_for(workspace, capsys):
    assert recommend_cli(workspace, "--min-accuracy", "0.99") == run.EXIT_NO_CHOICE
    assert "선택: 없음" in capsys.readouterr().out


def test_cli_json_output_parses(workspace, capsys):
    assert recommend_cli(workspace, "--min-accuracy", "0.9", "--json") == 0
    assert json.loads(capsys.readouterr().out)["chosen"]["name"] == "hybrid@0.9"


def test_cli_verifies_on_the_separate_cache(workspace, capsys):
    code = recommend_cli(
        workspace,
        "--min-accuracy", "0.9",
        "--verify-name", "ver",
        "--verify-dataset", str(workspace / "ver.jsonl"),
    )  # fmt: skip
    assert code == 0
    assert "검증 (`ver`, 30개)" in capsys.readouterr().out


def test_cli_warns_when_the_verification_set_was_already_used(workspace, capsys):
    (workspace / "ver.meta.json").write_text(
        json.dumps({"consumed": "2026-10-19: measured once"}), encoding="utf-8"
    )
    recommend_cli(
        workspace,
        "--min-accuracy", "0.9",
        "--verify-name", "ver",
        "--verify-dataset", str(workspace / "ver.jsonl"),
    )  # fmt: skip
    assert "이미 한 번 쓴 것으로 표시돼 있다(2026-10-19: measured once)" in capsys.readouterr().out


def test_cli_fails_the_run_when_the_fresh_data_does_not_vouch_for_the_choice(workspace, capsys):
    bad_items, bad_cached = build("b", [(27, 0.95, True), (3, 0.95, False)])
    write_dataset(workspace / "bad.jsonl", bad_items)
    write_cache(workspace / "cache", "bad", bad_items, bad_cached, make_meta())
    code = recommend_cli(
        workspace,
        "--min-accuracy", "0.9",
        "--verify-name", "bad",
        "--verify-dataset", str(workspace / "bad.jsonl"),
    )  # fmt: skip
    assert code == run.EXIT_NO_CHOICE and "불합격" in capsys.readouterr().out


def test_cli_refuses_a_mock_cache(workspace, capsys):
    items, cached = build("s", SELECT_GROUPS)
    write_cache(workspace / "cache", "mocked", items, cached, make_meta(judge="mock-judge"))
    assert recommend_cli(workspace, "--min-accuracy", "0.9", name="mocked") == run.EXIT_REFUSED
    assert "refused" in capsys.readouterr().err


def test_cli_reports_a_missing_cache_as_an_error(workspace, capsys):
    assert recommend_cli(workspace, "--min-accuracy", "0.9", name="nope") == run.EXIT_ERROR
    assert "No collected data for 'nope'" in capsys.readouterr().err


def test_cli_needs_the_dataset_that_belongs_to_the_verification_cache(workspace, capsys):
    code = recommend_cli(workspace, "--min-accuracy", "0.9", "--verify-name", "ver")
    assert code == run.EXIT_ERROR and "--verify-dataset" in capsys.readouterr().err


def test_cli_rejects_a_target_that_is_not_a_fraction(workspace, capsys):
    assert recommend_cli(workspace, "--min-accuracy", "95") == run.EXIT_ERROR
    assert "fraction" in capsys.readouterr().err
