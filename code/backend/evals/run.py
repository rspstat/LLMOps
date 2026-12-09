"""Routing evaluation CLI.

    uv run python -m evals.run validate
    uv run python -m evals.run collect --name mock-run --limit 20        # offline mocks by default
    uv run python -m evals.run report  --name mock-run
    # real models: set SMALL_PROVIDER / FRONTIER_PROVIDER / JUDGE_PROVIDER in .env, then
    ALLOW_LIVE_CALLS=1 uv run python -m evals.run collect --name real --budget-usd 0.25

`collect` is the only step that can call paid models. With anything other than the mock providers
it refuses to run unless ALLOW_LIVE_CALLS=1 is set in the shell AND --budget-usd is given
(--dry-run prints the estimate and calls nothing). `resmall` only calls a server on this machine
and refuses any other address. `report` only reads the cache.
"""

import argparse
import asyncio
import hashlib
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from dotenv import dotenv_values
from pydantic import ValidationError
from pydantic_settings.exceptions import SettingsError

from evals import resmall as resmall_mod
from evals.cache import CacheMeta, EvalCache
from evals.check import describe_load_errors, describe_raw_values, diagnose
from evals.collect import JudgeTarget, ModelTarget, collect, estimate, pending_items
from evals.recommend import MockCacheError, recommend, render_text, to_dict, verify
from evals.rejudge import estimate_cost, pending, rejudge, target_meta
from evals.report import build_report_data, write_report
from evals.schema import EvalItem, file_hash, load_items
from evals.scorers import RuleScorer
from gateway.pipeline import Price
from gateway.settings import Settings
from gateway.wiring import build_judge, build_registry, judge_price
from providers.llm_judge import MAX_JUDGE_TOKENS, PROMPT_VERSION
from providers.openai_compat import OpenAICompatProvider
from router.policy import get_policy

DEFAULT_DATASET = "evals/datasets/routing_v1.jsonl"
DEFAULT_CACHE_DIR = "evals/cache"
DEFAULT_OUT_DIR = "evals/reports"
# Dense near 1: Jev's probabilities saturate (first real run: min 0.94, median 1.0), so the
# interesting thresholds are 0.97-0.995, not 0.5-0.9.
DEFAULT_TAUS = "0.5,0.7,0.9,0.95,0.97,0.98,0.99,0.995"
DEFAULT_MAX_TOKENS = 64
MAX_TOKENS_CAP = 256

EXIT_OK, EXIT_ERROR, EXIT_REFUSED = 0, 1, 2
EXIT_NO_CHOICE = (
    3  # `recommend`: no threshold can be vouched for (or the check on fresh data failed)
)


def is_live(settings: Settings) -> bool:
    """Whether collecting would call anything that is paid or external."""
    return (
        settings.small_provider != "mock"
        or settings.frontier_provider != "mock"
        or settings.judge_provider == "jev"  # `classifier` runs locally
    )


def _extra_tag(extra_body: dict) -> str:
    """Part of a model's identity: extra request fields change its answers, so they change the
    cache key (switching thinking on or off must not reuse the other mode's answers)."""
    if not extra_body:
        return ""
    canonical = json.dumps(extra_body, sort_keys=True, ensure_ascii=False)
    return "+extra:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]


def build_targets(
    settings: Settings, policy_version: str | None = None
) -> tuple[ModelTarget, ModelTarget, JudgeTarget]:
    registry = build_registry(settings)
    policy = get_policy(policy_version or settings.router_policy)
    small_id = (
        "mock:small"
        if settings.small_provider == "mock"
        else (
            f"slm:{settings.slm_model}@{settings.slm_base_url}{_extra_tag(settings.slm_extra_body)}"
        )
    )
    frontier_id = (
        "mock:frontier"
        if settings.frontier_provider == "mock"
        else (
            f"openai:{settings.frontier_model}@{settings.frontier_base_url}"
            f"{_extra_tag(settings.frontier_extra_body)}"
        )
    )
    judge_id = {
        "mock": "mock:judge",
        "classifier": f"classifier:{Path(settings.router_classifier_dir).name}",
        "jev": f"jev:{settings.jev_model}@{settings.jev_base_url}",
        "llm": f"llm-{PROMPT_VERSION}:"
        + {"small": small_id, "frontier": frontier_id}[settings.llm_judge_route],
    }[settings.judge_provider]
    return (
        ModelTarget(
            registry.routes["small"],
            small_id,
            Price(settings.small_price_in_per_mtok, settings.small_price_out_per_mtok),
        ),
        ModelTarget(
            registry.routes["frontier"],
            frontier_id,
            Price(settings.frontier_price_in_per_mtok, settings.frontier_price_out_per_mtok),
        ),
        JudgeTarget(build_judge(settings), judge_id, judge_price(settings), policy),
    )


def select_items(items: Sequence[EvalItem], limit: int | None) -> list[EvalItem]:
    """A deterministic spread over languages and categories (file order is grouped, so the first
    N items would be all English / all factual)."""
    if limit is None:
        return list(items)
    return sorted(items, key=lambda i: hashlib.sha256(i.id.encode()).hexdigest())[:limit]


def _cmd_check(args: argparse.Namespace, settings: Settings | None) -> int:
    """Explain what .env will do. Prints names, on/off states and hosts, never key values."""
    env_path = Path(args.env_file)
    defined = dotenv_values(env_path) if env_path.exists() else {}
    print(f"{env_path}: {len(defined)}개 변수 정의됨" if env_path.exists() else f"{env_path}: 없음")
    try:
        settings = settings or Settings(_env_file=env_path)
    except (ValidationError, SettingsError) as exc:
        errors = describe_load_errors(exc)
        print(f"\n설정을 읽을 수 없습니다. 고쳐야 할 것 {len(errors)}개:")
        for number, line in enumerate(errors, start=1):
            print(f"  {number}. {line}")
        print("\n파일에 적힌 값 (키는 채워졌는지만 표시):")
        for line in describe_raw_values(defined):
            print(f"  {line}")
        return EXIT_ERROR
    lines, problems = diagnose(settings, defined, env_path.exists())
    for line in lines:
        print(line)
    if not problems:
        print("\n문제 없음: 설정이 서로 모순되지 않습니다.")
        return EXIT_OK
    print(f"\n고쳐야 할 것 {len(problems)}개:")
    for number, problem in enumerate(problems, start=1):
        print(f"  {number}. {problem}")
    print("\n파일에 적힌 값 (키는 채워졌는지만 표시):")
    for line in describe_raw_values(defined):
        print(f"  {line}")
    return EXIT_ERROR


def _cmd_validate(args: argparse.Namespace) -> int:
    items = load_items(args.dataset)
    by_lang = {lang: sum(1 for i in items if i.lang == lang) for lang in ("en", "ko")}
    print(f"{args.dataset}: {len(items)} items valid ({by_lang['en']} en, {by_lang['ko']} ko)")
    meta = Path(args.dataset).with_suffix(".meta.json")
    if meta.exists() and '"labels_reviewed": false' in meta.read_text(encoding="utf-8"):
        print("note: difficulty labels are still an unreviewed AI draft (labels_reviewed=false)")
    return EXIT_OK


def _cmd_collect(
    args: argparse.Namespace,
    environ: Mapping[str, str],
    settings: Settings,
    log: Callable[[str], None],
) -> int:
    items = select_items(load_items(args.dataset), args.limit)
    max_tokens = max(1, min(args.max_tokens, MAX_TOKENS_CAP))
    try:
        small, frontier, judge = build_targets(settings, args.policy)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    cache = EvalCache(args.cache_dir, args.name)
    todo = pending_items(items, cache, small, frontier, judge, max_tokens)
    est = estimate(todo, small, frontier, judge, max_tokens)

    live = is_live(settings)
    mode = "LIVE" if live else "mock"
    print(
        f"{len(items)} items selected, {len(todo)} to collect "
        f"({est.calls} calls, ~{est.input_tokens} input tokens, "
        f"up to {est.max_output_tokens} output tokens, est. cost <= ${est.cost_usd:.4f}) [{mode}]"
    )
    unpriced = settings.unpriced_billed_parts()
    if unpriced:
        print(
            f"WARNING: no price set for {', '.join(unpriced)}. The estimate above and --budget-usd "
            "would treat those calls as free.",
            file=sys.stderr,
        )
    if args.dry_run:
        print("dry run: nothing was called")
        return EXIT_OK

    if live:
        if environ.get("ALLOW_LIVE_CALLS") != "1":
            print(
                "Refusing live calls: set ALLOW_LIVE_CALLS=1 in the shell for this run.",
                file=sys.stderr,
            )
            return EXIT_REFUSED
        if args.budget_usd is None:
            print(
                "Refusing live calls without --budget-usd (use --dry-run to see the estimate).",
                file=sys.stderr,
            )
            return EXIT_REFUSED
        if unpriced:
            print(
                "Refusing live calls: the budget cannot be enforced without prices. Set "
                f"{', '.join(unpriced)} in .env (USD per 1M tokens, from the price list).",
                file=sys.stderr,
            )
            return EXIT_REFUSED

    cache.write_meta(
        CacheMeta(
            name=args.name,
            created_at=datetime.now(UTC).isoformat(),
            dataset=file_hash(args.dataset),
            small=small.identity,
            frontier=frontier.identity,
            judge=judge.identity,
            policy_version=judge.policy.version,
            max_tokens=max_tokens,
            prices={
                "small": {
                    "input": small.price.input_per_mtok,
                    "output": small.price.output_per_mtok,
                },
                "frontier": {
                    "input": frontier.price.input_per_mtok,
                    "output": frontier.price.output_per_mtok,
                },
                "judge": {
                    "input": judge.price.input_per_mtok,
                    "output": judge.price.output_per_mtok,
                },
            },
        )
    )
    stats = asyncio.run(
        collect(
            items,
            cache,
            small=small,
            frontier=frontier,
            judge=judge,
            max_tokens=max_tokens,
            budget_usd=args.budget_usd,
            progress=log,
        )
    )
    print(
        f"collected {stats.collected}, reused {stats.reused}, calls {stats.calls}, "
        f"spent ${stats.spent_usd:.6f}"
    )
    if stats.failed_items:
        print(
            f"{len(stats.failed_items)} item(s) had a failed call "
            "(recorded, and excluded from the report)"
        )
    if stats.empty_answers:
        print(
            f"WARNING: {len(stats.empty_answers)} item(s) got an EMPTY answer from a model. "
            "This is typical of a reasoning model that spent its whole --max-tokens budget "
            "thinking; those answers are scored wrong. Use a non-reasoning chat model or raise "
            f"--max-tokens (cap {MAX_TOKENS_CAP}). First: {', '.join(stats.empty_answers[:3])}",
            file=sys.stderr,
        )
    if stats.stopped_by_budget:
        print(f"stopped: budget ${args.budget_usd} reached; run again to continue from the cache")
    return EXIT_OK


def _cmd_rejudge(
    args: argparse.Namespace,
    environ: Mapping[str, str],
    settings: Settings,
    log: Callable[[str], None],
) -> int:
    """Judge-only collection over answers from another cache, with the same spending guard."""
    if args.name == args.source:
        print("error: --name must differ from --source", file=sys.stderr)
        return EXIT_ERROR
    source = EvalCache(args.cache_dir, args.source)
    meta, records = source.read_meta(), source.load()
    if meta is None or not records:
        print(f"No collected data for '{args.source}' in {args.cache_dir}.", file=sys.stderr)
        return EXIT_ERROR
    items = load_items(args.dataset)
    try:
        _, _, judge = build_targets(settings, args.policy)
    except (ValueError, ImportError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    target = EvalCache(args.cache_dir, args.name)
    todo = pending(items, records, target.load(), meta, judge)
    llm = settings.judge_provider == "llm"
    output_tokens = MAX_JUDGE_TOKENS if llm else 32
    cost = estimate_cost(todo, judge, output_tokens)
    route_provider = (
        settings.small_provider
        if settings.llm_judge_route == "small"
        else settings.frontier_provider
    )
    live = settings.judge_provider == "jev" or (llm and route_provider != "mock")
    print(
        f"{len(items)} items, {len(todo)} to judge with {judge.identity.split('@')[0]} "
        f"(judge calls only, est. cost <= ${cost:.4f}) [{'LIVE' if live else 'offline'}]"
    )
    unpriced = live and judge.price == Price()
    if unpriced:
        print("WARNING: no price set for the judge; the budget cannot count it.", file=sys.stderr)
    if args.dry_run:
        print("dry run: nothing was called")
        return EXIT_OK
    if live:
        if environ.get("ALLOW_LIVE_CALLS") != "1":
            print(
                "Refusing live calls: set ALLOW_LIVE_CALLS=1 in the shell for this run.",
                file=sys.stderr,
            )
            return EXIT_REFUSED
        if args.budget_usd is None or unpriced:
            print(
                "Refusing live calls without --budget-usd and a configured judge price.",
                file=sys.stderr,
            )
            return EXIT_REFUSED
    target.write_meta(target_meta(args.name, datetime.now(UTC).isoformat(), meta, judge))
    stats = asyncio.run(
        rejudge(items, records, meta, target, judge, budget_usd=args.budget_usd, progress=log)
    )
    print(
        f"judged {stats.judged}, reused {stats.reused}, not in source {stats.missing}, "
        f"spent ${stats.spent_usd:.6f}"
    )
    if stats.failed_items:
        print(f"{len(stats.failed_items)} judge call(s) failed (recorded as judge outages)")
    if stats.stopped_by_budget:
        print(f"stopped: budget ${args.budget_usd} reached; run again to continue")
    return EXIT_OK


def _cmd_resmall(args: argparse.Namespace, log: Callable[[str], None]) -> int:
    """Small-model-only collection from a self-served server, over answers from another cache."""
    if args.name == args.source:
        print("error: --name must differ from --source", file=sys.stderr)
        return EXIT_ERROR
    if not resmall_mod.is_loopback(args.base_url):
        print(
            "error: resmall is for a server on this machine (localhost / 127.0.0.1); "
            "use `collect` for hosted models, which can cost money.",
            file=sys.stderr,
        )
        return EXIT_REFUSED
    source = EvalCache(args.cache_dir, args.source)
    meta, records = source.read_meta(), source.load()
    if meta is None or not records:
        print(f"No collected data for '{args.source}' in {args.cache_dir}.", file=sys.stderr)
        return EXIT_ERROR
    items = select_items(load_items(args.dataset), args.limit)
    provider = OpenAICompatProvider(
        "slm", base_url=args.base_url, model=args.model, timeout_s=args.timeout
    )
    small = ModelTarget(provider, f"slm:{args.model}@{args.base_url}", Price())
    target = EvalCache(args.cache_dir, args.name)
    todo = resmall_mod.pending(items, records, target.load(), meta, small)
    print(
        f"{len(items)} items, {len(todo)} to answer with {args.model} at {args.base_url} "
        f"(local, no cost; frontier answers and judge decisions come from '{args.source}')"
    )
    if args.dry_run:
        print("dry run: nothing was called")
        return EXIT_OK
    target.write_meta(
        resmall_mod.target_meta(args.name, datetime.now(UTC).isoformat(), meta, small)
    )
    stats = asyncio.run(resmall_mod.resmall(items, records, meta, target, small, progress=log))
    print(
        f"answered {stats.collected}, reused {stats.reused}, not in source {stats.missing}, "
        f"failed {len(stats.failed_items)}, empty {len(stats.empty_answers)}"
    )
    return EXIT_OK


def _cmd_report(args: argparse.Namespace) -> int:
    items = load_items(args.dataset)
    cache = EvalCache(args.cache_dir, args.name)
    cached = cache.load()
    if not cached:
        print(
            f"No collected data for '{args.name}' in {args.cache_dir}. Run `collect` first.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    meta = cache.read_meta()
    meta_file = Path(args.dataset).with_suffix(".meta.json")
    labels_reviewed = None
    if meta_file.exists():
        labels_reviewed = '"labels_reviewed": true' in meta_file.read_text(encoding="utf-8")
    taus = [float(t) for t in args.taus.split(",") if t.strip()]
    data = asyncio.run(
        build_report_data(
            args.name,
            items,
            cached,
            RuleScorer(),
            taus,
            meta=meta,
            dataset_changed=bool(meta and meta.dataset != file_hash(args.dataset)),
            labels_reviewed=labels_reviewed,
        )
    )
    if data.n_usable == 0:
        print(
            "No usable items (every item is missing, stale or had a failed model call).",
            file=sys.stderr,
        )
        return EXIT_ERROR
    for path in write_report(data, args.out_dir):
        print(path)
    return EXIT_OK


def _dataset_notes(dataset: str) -> list[str]:
    """Warnings from a dataset's own metadata: a frozen hold-out that has already been used."""
    meta_file = Path(dataset).with_suffix(".meta.json")
    if not meta_file.exists():
        return []
    try:
        consumed = json.loads(meta_file.read_text(encoding="utf-8")).get("consumed")
    except ValueError:
        return []
    if not consumed:
        return []
    return [
        f"이 보류 데이터는 이미 한 번 쓴 것으로 표시돼 있다({str(consumed)[:110]}). 서로 다른 "
        "목표값으로 반복해서 확인하면 보류 데이터의 의미가 사라지므로 새 보류 데이터가 필요하다."
    ]


def _cmd_recommend(args: argparse.Namespace) -> int:
    if args.verify_name and not args.verify_dataset:
        print("error: --verify-name needs --verify-dataset", file=sys.stderr)
        return EXIT_ERROR
    cache = EvalCache(args.cache_dir, args.name)
    items, cached = load_items(args.dataset), cache.load()
    if not cached:
        print(
            f"No collected data for '{args.name}' in {args.cache_dir}. Run `collect` first.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    meta = cache.read_meta()
    scorer = RuleScorer()
    try:
        rec = asyncio.run(
            recommend(
                items,
                cached,
                scorer,
                floor=args.min_accuracy,
                confidence=args.confidence,
                meta=meta,
            )
        )
        if rec.chosen is not None and args.verify_name:
            check = EvalCache(args.cache_dir, args.verify_name)
            check_cached = check.load()
            if not check_cached:
                print(
                    f"No collected data for '{args.verify_name}' in {args.cache_dir}.",
                    file=sys.stderr,
                )
                return EXIT_ERROR
            rec.verification = asyncio.run(
                verify(
                    rec,
                    load_items(args.verify_dataset),
                    check_cached,
                    scorer,
                    cache_name=args.verify_name,
                    meta=check.read_meta(),
                    selection_meta=meta,
                    notes=_dataset_notes(args.verify_dataset),
                )
            )
    except MockCacheError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return EXIT_REFUSED
    print(
        json.dumps(to_dict(rec), ensure_ascii=False, indent=2) if args.json else render_text(rec),
        end="\n" if args.json else "",
    )
    vouched = rec.chosen is not None and (rec.verification is None or rec.verification.passed)
    return EXIT_OK if vouched else EXIT_NO_CHOICE


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    *,
    settings: Settings | None = None,
) -> int:
    environ = os.environ if environ is None else environ
    parser = argparse.ArgumentParser(prog="evals.run", description="Routing evaluation.")
    sub = parser.add_subparsers(dest="command", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--dataset", default=DEFAULT_DATASET)

    def named(p: argparse.ArgumentParser) -> None:
        common(p)
        p.add_argument("--name", default="run", help="cache / report name")
        p.add_argument("--cache-dir", default=DEFAULT_CACHE_DIR)

    common(sub.add_parser("validate", help="check the dataset file"))

    check_p = sub.add_parser("check", help="explain what .env will do (never prints key values)")
    check_p.add_argument("--env-file", default=".env")

    collect_p = sub.add_parser("collect", help="call the judge and both models once per item")
    named(collect_p)
    collect_p.add_argument("--limit", type=int, help="use a deterministic sample of N items")
    collect_p.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    collect_p.add_argument(
        "--policy", help="judge policy version (default: ROUTER_POLICY, see router/policy.py)"
    )
    collect_p.add_argument(
        "--budget-usd", type=float, help="stop starting new items once this is spent"
    )
    collect_p.add_argument(
        "--dry-run", action="store_true", help="print the estimate, call nothing"
    )

    report_p = sub.add_parser(
        "report", help="replay configurations over the cache and write a report"
    )
    named(report_p)
    report_p.add_argument("--taus", default=DEFAULT_TAUS, help="comma-separated promote thresholds")
    report_p.add_argument("--out-dir", default=DEFAULT_OUT_DIR)

    recommend_p = sub.add_parser(
        "recommend", help="pick the cheapest threshold whose accuracy can be vouched for"
    )
    named(recommend_p)
    recommend_p.add_argument(
        "--min-accuracy", type=float, required=True, help="accuracy target as a fraction, e.g. 0.95"
    )
    recommend_p.add_argument(
        "--confidence", type=float, default=0.95, help="one-sided confidence of the lower bound"
    )
    recommend_p.add_argument(
        "--verify-name", help="cache to measure the chosen threshold on, apart from the choice"
    )
    recommend_p.add_argument("--verify-dataset", help="dataset file belonging to --verify-name")
    recommend_p.add_argument("--json", action="store_true", help="machine-readable output")

    rejudge_p = sub.add_parser(
        "rejudge", help="run the configured judge over answers already collected"
    )
    named(rejudge_p)
    rejudge_p.add_argument("--source", required=True, help="cache to take the answers from")
    rejudge_p.add_argument("--policy", help="judge policy version (default: ROUTER_POLICY)")
    rejudge_p.add_argument(
        "--budget-usd", type=float, help="stop starting new items once this is spent"
    )
    rejudge_p.add_argument(
        "--dry-run", action="store_true", help="print the estimate, call nothing"
    )

    resmall_p = sub.add_parser(
        "resmall", help="answer with a self-served small model, keep the rest from a source cache"
    )
    named(resmall_p)
    resmall_p.add_argument("--source", required=True, help="cache to take frontier + judge from")
    resmall_p.add_argument("--model", required=True, help="model name the local server expects")
    resmall_p.add_argument("--base-url", default="http://localhost:8001/v1")
    resmall_p.add_argument("--timeout", type=float, default=120.0, help="seconds per request")
    resmall_p.add_argument("--limit", type=int, help="use a deterministic sample of N items")
    resmall_p.add_argument("--dry-run", action="store_true", help="print the plan, call nothing")

    args = parser.parse_args(argv)
    try:
        if args.command == "validate":
            return _cmd_validate(args)
        if args.command == "check":
            return _cmd_check(args, settings)
        if args.command == "collect":
            return _cmd_collect(args, environ, settings or Settings(), print)
        if args.command == "recommend":
            return _cmd_recommend(args)
        if args.command == "rejudge":
            return _cmd_rejudge(args, environ, settings or Settings(), print)
        if args.command == "resmall":
            return _cmd_resmall(args, print)
        return _cmd_report(args)
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
